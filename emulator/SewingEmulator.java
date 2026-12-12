import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import ghidra.GhidraApplicationLayout;
import ghidra.framework.Application;
import ghidra.framework.ApplicationConfiguration;
import ghidra.pcode.emu.PcodeEmulator;
import ghidra.pcode.emu.PcodeThread;
import ghidra.pcode.exec.PcodeExecutorState;
import ghidra.pcode.exec.PcodeExecutorStatePiece.Reason;
import ghidra.program.model.address.Address;
import ghidra.program.model.address.AddressSpace;
import ghidra.program.model.lang.Language;
import ghidra.program.model.lang.LanguageID;
import ghidra.program.model.lang.Register;
import ghidra.program.util.DefaultLanguageService;

import javax.imageio.ImageIO;
import java.awt.image.BufferedImage;
import java.io.*;
import java.net.InetSocketAddress;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.*;
import java.util.concurrent.CopyOnWriteArrayList;

/**
 * RX63N Sewing Machine Hardware & Pre-Flash Firmware Emulator (Renesas RX63N).
 *
 * Loads any .lof (or 2MB .bin) firmware directly on Ghidra 12.2's RX SLEIGH P-Code CPU,
 * validates pre-flash safety invariants, renders the 128x64 monochrome LCD framebuffer,
 * and serves an interactive web front-panel with clickable keypad matrix & telemetry.
 */
public class SewingEmulator {

    static final long FLASH_BASE = 0xFFE00000L;
    static final int  FLASH_SIZE = 0x00200000; // 2 MiB
    static final long BOOTLOADER_START = 0xFFFDC000L;

    // Hardware & OS addresses (OP314057A defaults; adjusted automatically for v49 if needed)
    long addrInitsct      = 0xFFEB6B50L;
    long addrMain         = 0xFFE7EDF5L;
    long addrMainLoop     = 0xFFE7F067L;
    long addrEmbMainLoop  = 0xFFE81466L;
    long addrLcdFlush     = 0xFFE65D21L;
    long addrFatalHalt    = 0xFFE80BBDL;
    long addrBuzzerTrig   = 0xFFE6C1AAL;
    long addrDelayMs      = 0xFFE6C24FL;
    long addrUsbDelay1    = 0xFFEC1DE1L;
    long addrUsbDelay2    = 0xFFEC1DC7L;
    long addrDfRead       = 0xFFE96D20L;
    long addrDfWrite      = 0xFFE96F51L;
    long addrDfPrepWrite  = 0xFFE98395L;
    long addrDfErase      = 0xFFE9758CL;
    long addrDfClose      = 0xFFE96BF8L;
    long addrDfInit       = 0xFFE950FEL;
    long addrEmbMove      = 0xFFEB0016L;
    long addrEmbHomeXY    = 0xFFEB0260L;
    long addrEmbHomeFrame = 0xFFEB04BBL;
    long addrEmbLookahead = 0xFFE99F06L;
    long addrEmbOutline   = 0xFFEB4A96L;
    long addrEmbScale     = 0xFFEB569DL;
    long addrEmbRotate    = 0xFFEB5756L;
    long addrLcdFb        = 0x000020CBL;
    long addrSysTickFlags = 0x000008D0L;
    long addrKeyMatrix    = 0x000008D2L;
    long addrBootFlags    = 0x00001ED8L;
    long addrOpMode       = 0x00001F24L;
    long addrHoopIdx      = 0x00012AEAL;
    long addrEmbScreen    = 0x00012A9CL;
    long addrAdcRingA     = 0x0000090AL;
    long addrAdcRingB     = 0x0000091CL;
    long addrBuzzerCnt    = 0x000008FEL;
    long addrDelayCnt     = 0x000008FCL;
    long addrFvtMin       = 0xFFEC98DBL;
    long addrFvtMax       = 0xFFEC98E6L;
    long stackMinSafe     = 0x0001D33CL;
    long stackMaxSafe     = 0x0001E73CL;
    long initIsp          = 0x0001E33CL;
    long initUsp          = 0x0001E73CL;

    static class LofLoadResult {
        byte[] flash = new byte[FLASH_SIZE];
        String header = "";
        String versionStr = "";
        long resetVector = 0;
        long s7Entry = 0;
        int s3Records = 0;
        int badChecksums = 0;
        int bootloaderViolations = 0;
        boolean mdeOk = true;
        boolean idCodeUnlocked = true;
        List<String> warnings = new ArrayList<>();
        List<String> errors = new ArrayList<>();
    }

    static LofLoadResult loadFirmware(Path path) throws IOException {
        LofLoadResult res = new LofLoadResult();
        Arrays.fill(res.flash, (byte) 0xFF);
        byte[] raw = Files.readAllBytes(path);
        String name = path.getFileName().toString().toLowerCase(Locale.ROOT);

        if (name.endsWith(".bin") && raw.length == FLASH_SIZE) {
            System.arraycopy(raw, 0, res.flash, 0, FLASH_SIZE);
            res.header = "(raw 2MB .bin)";
            res.s7Entry = FLASH_BASE;
        } else {
            // Parse .lof Motorola S-Record file
            List<String> lines = Files.readAllLines(path, StandardCharsets.US_ASCII);
            for (int i = 0; i < lines.size(); i++) {
                String line = lines.get(i).trim();
                if (line.isEmpty()) continue;
                if (i == 0 && !line.startsWith("S")) {
                    res.header = line;
                    if (!line.contains("_PE_")) {
                        res.warnings.add("Line 1 header does not look like a firmware header (XXXX_PE_<version>_<date>): " + line);
                    }
                    continue;
                }
                if (!line.startsWith("S") || line.length() < 10) {
                    res.errors.add("Line " + (i + 1) + ": malformed S-record");
                    continue;
                }
                String rtype = line.substring(0, 2);
                byte[] b = hexToBytes(line.substring(2));
                int cnt = b[0] & 0xFF;
                int sum = 0;
                for (int k = 0; k < b.length - 1; k++) sum += (b[k] & 0xFF);
                int expected = (~sum) & 0xFF;
                if (cnt != b.length - 1 || expected != (b[b.length - 1] & 0xFF)) {
                    res.badChecksums++;
                }
                if (rtype.equals("S3")) {
                    res.s3Records++;
                    long addr = ((b[1] & 0xFFL) << 24) | ((b[2] & 0xFFL) << 16)
                              | ((b[3] & 0xFFL) << 8)  |  (b[4] & 0xFFL);
                    int dlen = b.length - 6;
                    if (addr < FLASH_BASE || addr + dlen > FLASH_BASE + FLASH_SIZE) {
                        res.errors.add(String.format("S3 address 0x%08X outside RX63N 2MB flash", addr));
                        continue;
                    }
                    if (addr >= BOOTLOADER_START) {
                        // Only stock all-0xFF option-setting records at 0xFFFFFF80 & 0xFFFFFFA0 are allowed
                        boolean isAllowedOpt = (addr == 0xFFFFFF80L && dlen == 4)
                                            || (addr == 0xFFFFFFA0L && dlen == 16);
                        boolean allFF = true;
                        for (int k = 0; k < dlen; k++) {
                            if ((b[5 + k] & 0xFF) != 0xFF) allFF = false;
                        }
                        if (!isAllowedOpt || !allFF) {
                            res.bootloaderViolations++;
                            res.errors.add(String.format(
                                "DANGER: write to protected bootloader/option flash at 0x%08X (%d bytes)!", addr, dlen));
                        }
                    }
                    int off = (int) (addr - FLASH_BASE);
                    System.arraycopy(b, 5, res.flash, off, dlen);
                } else if (rtype.equals("S7")) {
                    res.s7Entry = ((b[1] & 0xFFL) << 24) | ((b[2] & 0xFFL) << 16)
                                | ((b[3] & 0xFFL) << 8)  |  (b[4] & 0xFFL);
                }
            }
        }

        // Check version string, reset vector, MDE & ID code
        int verOff = (int) (0xFFFDBFC0L - FLASH_BASE);
        StringBuilder vs = new StringBuilder();
        for (int i = 0; i < 16; i++) {
            int c = res.flash[verOff + i] & 0xFF;
            if (c == 0 || c == 0xFF) break;
            vs.append((char) c);
        }
        res.versionStr = vs.toString();

        res.resetVector = readLE32(res.flash, (int) (0xFFFDBFFCL - FLASH_BASE));
        if (res.resetVector != 0xFFE00000L) {
            res.errors.add(String.format("Reset vector at 0xFFFDBFFC is 0x%08X (expected 0xFFE00000)", res.resetVector));
        }

        long mde = readLE32(res.flash, (int) (0xFFFFFF80L - FLASH_BASE));
        if (mde != 0xFFFFFFFFL) {
            res.mdeOk = false;
            res.errors.add(String.format("MDE at 0xFFFFFF80 is 0x%08X (expected 0xFFFFFFFF little-endian)", mde));
        }
        for (int i = 0; i < 16; i++) {
            if ((res.flash[(int) (0xFFFFFFA0L - FLASH_BASE) + i] & 0xFF) != 0xFF) {
                res.idCodeUnlocked = false;
            }
        }
        if (!res.idCodeUnlocked) {
            res.errors.add("ID Code at 0xFFFFFFA0..AF is not all 0xFF — could lock MCU debug access!");
        }
        if (res.badChecksums > 0) {
            res.errors.add(res.badChecksums + " S-record lines have invalid checksums");
        }
        return res;
    }

    static byte[] hexToBytes(String hex) {
        int n = hex.length() / 2;
        byte[] out = new byte[n];
        for (int i = 0; i < n; i++) {
            out[i] = (byte) Integer.parseInt(hex.substring(i * 2, i * 2 + 2), 16);
        }
        return out;
    }

    static long readLE32(byte[] buf, int off) {
        return (buf[off] & 0xFFL)
             | ((buf[off + 1] & 0xFFL) << 8)
             | ((buf[off + 2] & 0xFFL) << 16)
             | ((buf[off + 3] & 0xFFL) << 24);
    }

    // Emulator runtime state
    final Path firmwarePath;
    LofLoadResult fw;
    Language rxLang;
    AddressSpace ramSpace;
    PcodeEmulator emu;
    PcodeThread<byte[]> thread;
    PcodeExecutorState<byte[]> shared;
    PcodeExecutorState<byte[]> tstate;
    Register regSP, regISP, regUSP, regR1;

    // Live hardware & safety state
    volatile boolean running = false;
    volatile boolean paused = false;
    volatile boolean factoryBoot = false;
    volatile boolean embUnitAttached = false;
    volatile int carriageX = 0;
    volatile int carriageY = 0;
    volatile long totalSteps = 0;
    volatile long instPerSec = 0;
    volatile long lastPc = 0;
    volatile long lastSp = 0;
    volatile long minSpSeen = 0xFFFFFFFFL;
    volatile boolean reachedInitsct = false;
    volatile boolean reachedMain = false;
    volatile boolean reachedMainLoop = false;
    volatile long mainLoopCount = 0;
    volatile long lcdFlushCount = 0;
    volatile long buzzerCount = 0;
    volatile long lastBuzzerMs = 0;
    volatile int footPedalAdc = 1023; // 1023 = released, < 230 = pressed
    volatile int speedSliderAdc = 512; // 0..1023 vertical speed slider (AD_ADDRB Ch1)
    volatile int fatalHaltCode = -1;
    volatile long exceptionPc = 0;
    volatile String runtimeError = null;
    volatile boolean stackOverflow = false;

    // Virtual 8-column x 8-bit keypad matrix (active-high here, mirrored to firmware 0x08d2..0x08d9)
    final int[] keyCols = new int[8];
    final byte[] latestLcd = new byte[1024];
    final List<String> eventLog = new CopyOnWriteArrayList<>();
    // Virtual E2 DataFlash record store (persists Language, Contrast, Saved Stitches, Embroidery state across reboots!)
    final Map<Integer, byte[]> virtualEeprom = new HashMap<>();

    SewingEmulator(Path firmwarePath) throws Exception {
        this.firmwarePath = firmwarePath;
        ApplicationConfiguration cfg = new ApplicationConfiguration();
        Application.initializeApplication(new GhidraApplicationLayout(), cfg);
        this.rxLang = DefaultLanguageService.getLanguageService().getLanguage(new LanguageID("RX:LE:32:RXv2"));
        this.ramSpace = rxLang.getDefaultSpace();
        this.regSP  = rxLang.getRegister("SP");
        this.regISP = rxLang.getRegister("ISP");
        this.regUSP = rxLang.getRegister("USP");
        this.regR1  = rxLang.getRegister("R1");
        reload(false);
    }

    void logEvent(String msg) {
        eventLog.add(String.format("[%d] %s", totalSteps, msg));
        while (eventLog.size() > 60) eventLog.remove(0);
    }

    synchronized void reload(boolean factoryMode) throws Exception {
        reload(factoryMode, this.embUnitAttached);
    }

    synchronized void reload(boolean factoryMode, boolean withEmbUnit) throws Exception {
        this.factoryBoot = factoryMode;
        this.embUnitAttached = withEmbUnit;
        this.carriageX = 0;
        this.carriageY = 0;
        this.fw = loadFirmware(firmwarePath);
        configureVariantAddresses();

        this.emu = new PcodeEmulator(rxLang);
        this.thread = emu.newThread();
        this.shared = emu.getSharedState();
        this.tstate = thread.getState();

        // Load 2MB flash into 0xFFE00000
        shared.setVar(ramSpace, FLASH_BASE, FLASH_SIZE, false, fw.flash);

        // Zero 128KB RAM and MMIO peripheral space (avoids noisy uninitialized-read warnings)
        shared.setVar(ramSpace, 0x00000000L, 0x00020000, false, new byte[0x00020000]);
        shared.setVar(ramSpace, 0x00080000L, 0x00030000, false, new byte[0x00030000]);

        // Initialize E2 DataFlash (32KB erased 0xFF)
        byte[] df = new byte[0x8000];
        Arrays.fill(df, (byte) 0xFF);
        shared.setVar(ramSpace, 0x00100000L, 0x8000, false, df);

        // Initialize GPIO input ports accurately:
        //  - PORT3 = 0xFF (Thread Cut sensor idle)
        //  - PORTD = 0xFF (needle at TDC / UP, optical sensors idle)
        //  - PORTB, PORTF, PORTJ = 0xFF (active-low buttons unpressed; normal LCD boot)
        //  - PORT7 = 0xB0 (SPDT Bobbin Winder switch: bit7=1, bit6=0 -> normal sewing mode)
        //  - PORT8 = 0xFF (detached) OR 0xE7 (Embroidery Unit attached: bit5=1 lever OK, bit4=0 connected, bit3=0 type)
        //  - PORTC = 0x02 (presser foot up for embroidery homing) OR 0x00 (down for sewing)
        writeU8(0x0008C043L, 0xFF);
        writeU8(0x0008C047L, 0xB0);
        writeU8(0x0008C048L, withEmbUnit ? 0xE7 : 0xFF);
        writeU8(0x0008C04BL, 0xFF);
        writeU8(0x0008C04CL, withEmbUnit ? 0x02 : 0x00);
        writeU8(0x0008C04DL, 0xFF);
        writeU8(0x0008C04FL, 0xFF);
        writeU8(0x0008C052L, 0xFF);

        // Initialize SCI6_SSR (0x8A0C4) = TDRE | TEND (0x84), FCU FSTATR0 (0x7FFFB0) = FRDY (0x80)
        writeU8(0x0008A0C4L, 0x84);
        writeU8(0x007FFFB0L, 0x80);
        writeU8(0x007FFFB1L, 0x00);

        // Initialize ADC (released foot pedal = 0x3FF)
        writeU16(0x00089800L, footPedalAdc);
        writeU16(0x00089802L, 0x0200);

        // Initialize CPU registers
        writeReg32(regSP,  initIsp);
        writeReg32(regISP, initIsp);
        writeReg32(regUSP, initUsp);
        for (int r = 1; r <= 15; r++) {
            writeReg32(rxLang.getRegister("R" + r), 0);
        }
        thread.overrideCounter(ramSpace.getAddress(FLASH_BASE));

        // Reset counters
        totalSteps = 0;
        lastPc = FLASH_BASE;
        lastSp = initIsp;
        minSpSeen = initIsp;
        reachedInitsct = false;
        reachedMain = false;
        reachedMainLoop = false;
        mainLoopCount = 0;
        lcdFlushCount = 0;
        buzzerCount = 0;
        fatalHaltCode = -1;
        exceptionPc = 0;
        runtimeError = null;
        stackOverflow = false;
        Arrays.fill(latestLcd, (byte) 0);
        Arrays.fill(keyCols, 0);
        eventLog.clear();
        logEvent("Loaded " + firmwarePath.getFileName() + " (" + fw.header + ", ver=" + fw.versionStr + ")");
    }

    void configureVariantAddresses() {
        // Read ISP/USP directly from PowerON_Reset_PC (0xFFE00003 & 0xFFE0000A) so ANY variant works!
        initIsp = readLE32(fw.flash, 3);
        initUsp = readLE32(fw.flash, 10);
        if (initIsp < 0x1000 || initIsp > 0x20000) initIsp = 0x0001E33CL;
        if (initUsp < 0x1000 || initUsp > 0x20000) initUsp = 0x0001E73CL;
        stackMaxSafe = initUsp;
        stackMinSafe = initIsp - 0x1000;

        // Read exact BSR.A targets from 0xFFE0001E (_INITSCT) and 0xFFE00037 (main)
        addrInitsct = decodeBsrA(0x1E);
        addrMain    = decodeBsrA(0x37);

        // Read FVT min/max exception handler range from 0xFFFDBFD0..0xFFFDBFF8
        long fMin = Long.MAX_VALUE, fMax = 0;
        for (int i = 0; i < 11; i++) {
            long v = readLE32(fw.flash, (int) (0xFFFDBFD0L - FLASH_BASE) + i * 4);
            if (v >= FLASH_BASE && v < BOOTLOADER_START) {
                if (v < fMin) fMin = v;
                if (v > fMax) fMax = v;
            }
        }
        if (fMin <= fMax) {
            addrFvtMin = fMin;
            addrFvtMax = fMax;
        }

        if (fw.versionStr.startsWith("00049")) {
            // Version 00049B addresses
            addrMainLoop = 0xFFE80506L;
            addrLcdFlush = 0xFFE65D25L;
            addrFatalHalt = 0xFFE81F45L;
            addrDelayMs  = 0xFFE6C253L;
            addrDfRead   = 0xFFE99AD4L;
            addrDfClose  = 0xFFE999ACL;
            addrDfInit   = 0xFFE97EA2L;
            addrUsbDelay1 = 0xFFEC5711L;
            addrUsbDelay2 = 0xFFEC56F7L;
            addrEmbMove   = 0;
            addrEmbHomeXY = 0;
            addrEmbHomeFrame = 0;
            addrEmbLookahead = 0;
            addrEmbOutline   = 0;
            addrEmbScale     = 0;
            addrEmbRotate    = 0;
            addrEmbMainLoop  = 0;
        }
    }

    long decodeBsrA(int off) {
        int disp = (fw.flash[off + 1] & 0xFF)
                 | ((fw.flash[off + 2] & 0xFF) << 8)
                 | ((fw.flash[off + 3] & 0xFF) << 16);
        if ((disp & 0x800000) != 0) disp |= 0xFF000000;
        return (FLASH_BASE + off + disp) & 0xFFFFFFFFL;
    }

    int readU8(long addr) {
        return shared.getVar(ramSpace, addr, 1, false, Reason.INSPECT)[0] & 0xFF;
    }

    void writeU8(long addr, int val) {
        shared.setVar(ramSpace, addr, 1, false, new byte[]{(byte) (val & 0xFF)});
    }

    void writeU16(long addr, int val) {
        shared.setVar(ramSpace, addr, 2, false, new byte[]{(byte) (val & 0xFF), (byte) ((val >> 8) & 0xFF)});
    }

    long readU32(long addr) {
        byte[] b = shared.getVar(ramSpace, addr, 4, false, Reason.INSPECT);
        return readLE32(b, 0);
    }

    long readReg32(Register reg) {
        byte[] b = tstate.getVar(reg, Reason.INSPECT);
        return readLE32(b, 0);
    }

    void writeReg32(Register reg, long val) {
        byte[] b = ByteBuffer.allocate(4).order(ByteOrder.LITTLE_ENDIAN).putInt((int) val).array();
        tstate.setVar(reg, b);
    }

    void returnFromSubroutine(Long retR1) {
        if (retR1 != null) writeReg32(regR1, retR1);
        long sp = readReg32(regSP);
        long retAddr = readU32(sp);
        writeReg32(regSP, sp + 4);
        thread.overrideCounter(ramSpace.getAddress(retAddr));
    }

    void simulateCmt0Tick() {
        int cmstr0 = readU8(0x00088000L);
        if ((cmstr0 & 1) == 0) return;

        // 1. Set g_SysTickFlags bit 0 (used by keypad poll & boot wait)
        writeU8(addrSysTickFlags, readU8(addrSysTickFlags) | 1);

        // 2. Feed ADC ring buffers (Ch0 = foot pedal, Ch1 = speed slider)
        int pedal = footPedalAdc;
        int speed = speedSliderAdc;
        writeU16(0x00089800L, pedal);
        writeU16(0x00089802L, speed);
        for (int i = 0; i < 9; i++) {
            writeU16(addrAdcRingA + i * 2L, pedal);
            writeU16(addrAdcRingB + i * 2L, speed);
        }

        // 3. Mirror virtual keypad matrix into firmware's 0x08d2..0x08d8 debouncer slots
        synchronized (keyCols) {
            for (int col = 0; col < 7; col++) {
                writeU8(addrKeyMatrix + col, keyCols[col]);
            }
        }

        // 4. Decrement delay/buzzer software counters if active
        int delayCnt = (readU8(addrDelayCnt) | (readU8(addrDelayCnt + 1) << 8));
        if (delayCnt > 0) {
            delayCnt = Math.max(0, delayCnt - 1);
            writeU16(addrDelayCnt, delayCnt);
        }

        // 5. Simulate MTU0 sewing stepper completion (matches isr_mtu0_sewing_stepper_step @ 0xFFE65317)
        int mtuTstr = readU8(0x00088680L);
        if ((mtuTstr & 1) != 0) {
            writeU8(0x00088680L, mtuTstr & ~1);
            writeU8(0x00088704L, readU8(0x00088704L) & ~1);
            writeU8(0x00001EF0L, readU8(0x00001EF0L) & ~8);
            writeU8(0x00001EF7L, 0);
            writeU8(0x00000461L, readU8(0x00000461L) & ~2);
        }
        // 6. Simulate MTU1 tension/cutter stepper completion (matches isr_mtu1_timer_handler @ 0xFFE88AA3)
        mtuTstr = readU8(0x00088680L);
        if ((mtuTstr & 2) != 0) {
            writeU8(0x00088680L, mtuTstr & ~2);
            writeU8(0x00088784L, readU8(0x00088784L) & ~1);
            writeU8(0x0000204DL, readU8(0x0000204DL) & ~8);
            writeU8(0x00001F0CL, readU8(0x00001F0CL) & ~4);
            int targetPos = readU8(0x00002040L) | (readU8(0x00002041L) << 8);
            writeU16(0x0000203EL, targetPos);
        }
        // 7. Advance Embroidery splash delay timer (matches isr_cmt0_system_tick_and_adc @ 0xFFE697E6)
        int embFlags = readU8(0x00012B34L);
        if ((embFlags & 0x10) != 0) {
            int splashCnt = readU8(0x00012AA4L) | (readU8(0x00012AA5L) << 8);
            splashCnt += 250;
            if (splashCnt >= 8000) {
                writeU8(0x00012B34L, embFlags & ~0x10);
                writeU16(0x00012AA4L, 0);
            } else {
                writeU16(0x00012AA4L, splashCnt);
            }
        }
    }

    synchronized boolean stepBatch(int count) {
        if (runtimeError != null || fatalHaltCode >= 0 || exceptionPc != 0) return false;
        long t0 = System.nanoTime();
        int executed = 0;

        for (int i = 0; i < count; i++) {
            long pc = thread.getCounter().getOffset();
            lastPc = pc;
            long sp = readReg32(regSP);
            lastSp = sp;
            if (reachedMain && sp > 0 && sp < minSpSeen) {
                minSpSeen = sp;
                if (sp < stackMinSafe) {
                    stackOverflow = true;
                    logEvent(String.format("WARNING: Stack below safe floor! SP=0x%08X < 0x%08X", sp, stackMinSafe));
                }
            }

            // Detect invalid PC
            if (pc < FLASH_BASE || pc >= BOOTLOADER_START) {
                runtimeError = String.format("Invalid PC 0x%08X (jumped outside application flash)", pc);
                logEvent("ERROR: " + runtimeError);
                return false;
            }
            // Detect RX hardware exception handlers (FVT[0..10])
            if (pc >= addrFvtMin && pc <= addrFvtMax) {
                exceptionPc = pc;
                runtimeError = String.format("CPU Exception handler hit at 0x%08X", pc);
                logEvent("ERROR: " + runtimeError);
                return false;
            }

            // Sync SP = USP right before PowerON_Reset_PC calls main()
            if (pc == 0xFFE00037L) {
                writeReg32(regSP, readReg32(regUSP));
            }
            if (pc == addrInitsct && !reachedInitsct) {
                reachedInitsct = true;
                logEvent("Reached _INITSCT (RAM init)");
            }
            if (pc == addrMain && !reachedMain) {
                reachedMain = true;
                logEvent(String.format("Reached main()! SP=0x%08X", readReg32(regSP)));
            }
            if (pc == addrMainLoop || (addrEmbMainLoop != 0 && pc == addrEmbMainLoop)) {
                mainLoopCount++;
                if (!reachedMainLoop) {
                    reachedMainLoop = true;
                    logEvent(pc == addrMainLoop
                        ? "Entered main superloop (sew_main_state_machine)!"
                        : "Entered Embroidery superloop (emb_ui_ffeafb1e)!");
                }
            }
            if (pc == addrFatalHalt) {
                fatalHaltCode = (int) readReg32(regR1);
                runtimeError = "Firmware called fatal hardware error halt (code=" + fatalHaltCode + ")";
                logEvent("FATAL: " + runtimeError);
                return false;
            }
            if (pc == addrBuzzerTrig) {
                buzzerCount++;
                lastBuzzerMs = System.currentTimeMillis();
                logEvent("Buzzer beep #" + buzzerCount);
            }

            // Virtual E2 DataFlash (Renesas DATFRX Virtual EEPROM) — prevents code=8 on Language/Settings save!
            if (pc == addrDfRead) {
                long infoPtr = readReg32(regR1);
                int recId = readU8(infoPtr) | (readU8(infoPtr + 1) << 8);
                byte[] rec = virtualEeprom.get(recId);
                if (rec != null) {
                    long dfAddr = 0x00100000L + (recId & 0x1F) * 0x400L;
                    shared.setVar(ramSpace, dfAddr, rec.length, false, rec);
                    writeU16(infoPtr + 2, rec.length);
                    byte[] pBytes = ByteBuffer.allocate(4).order(ByteOrder.LITTLE_ENDIAN).putInt((int) dfAddr).array();
                    shared.setVar(ramSpace, infoPtr + 8, 4, false, pBytes);
                    returnFromSubroutine(0L); // 0 = found
                } else {
                    returnFromSubroutine(4L); // 4 = not found -> use factory defaults
                }
                executed++; totalSteps++;
                continue;
            }
            if (pc == addrDfPrepWrite) {
                returnFromSubroutine(0L); // 0 = write check OK
                executed++; totalSteps++;
                continue;
            }
            if (pc == addrDfWrite) {
                long infoPtr = readReg32(regR1);
                int recId = readU8(infoPtr) | (readU8(infoPtr + 1) << 8);
                int len   = readU8(infoPtr + 2) | (readU8(infoPtr + 3) << 8);
                long dataPtr = readU32(infoPtr + 8);
                if (len > 0 && len <= 1024 && dataPtr < 0x20000L) {
                    byte[] payload = shared.getVar(ramSpace, dataPtr, len, false, Reason.INSPECT);
                    virtualEeprom.put(recId, payload.clone());
                    logEvent(String.format("EEPROM saved record #%d (%d bytes)", recId, len));
                }
                // Signal async write complete (DAT_0000FE00 = 0)
                writeU8(0x0000FE00L, 0);
                returnFromSubroutine(0L); // 0 = write OK
                executed++; totalSteps++;
                continue;
            }
            if (pc == addrDfErase) {
                int recId = (int) readReg32(regR1);
                virtualEeprom.remove(recId);
                writeU8(0x0000FE00L, 0);
                logEvent("EEPROM erased record #" + recId);
                returnFromSubroutine(0L);
                executed++; totalSteps++;
                continue;
            }
            // Virtual Embroidery Carriage Steppers & Homing (allows instant live Embroidery Mode preview!)
            if (pc == addrEmbMove) {
                short dx = (short) readReg32(regR1);
                short dy = (short) readReg32(rxLang.getRegister("R2"));
                carriageX += dx;
                carriageY += dy;
                int curX = (short) (readU8(0x00012ADAL) | (readU8(0x00012ADBL) << 8));
                int curY = (short) (readU8(0x00012ADCL) | (readU8(0x00012ADDL) << 8));
                writeU16(0x00012ADAL, (curX + dx) & 0xFFFF);
                writeU16(0x00012ADCL, (curY + dy) & 0xFFFF);
                writeU8(0x00012B6AL, 0);
                writeU8(0x00012B82L, 0);
                writeU8(0x00012B64L, 0);
                writeU8(0x00012B65L, 0);
                writeU8(0x00012B80L, 0);
                writeU8(0x00012B6FL, 0);
                returnFromSubroutine(null);
                executed++; totalSteps++;
                continue;
            }
            if (pc == addrEmbHomeXY) {
                carriageX = 0; carriageY = 0;
                writeU8(0x00012B66L, readU8(0x00012B66L) & ~1);
                writeU8(0x00012B68L, readU8(0x00012B68L) & ~1);
                writeU8(0x00012B67L, readU8(0x00012B67L) | 1);
                logEvent("Embroidery Unit X/Y carriage homed OK");
                returnFromSubroutine(1L); // 1 = success
                executed++; totalSteps++;
                continue;
            }
            if (pc == addrEmbHomeFrame) {
                writeU16(0x00012ADCL, 0);
                writeU8(0x00012B66L, readU8(0x00012B66L) & ~4);
                writeU8(0x00012B68L, readU8(0x00012B68L) & ~4);
                writeU8(0x00012B67L, readU8(0x00012B67L) | 4);
                logEvent("Embroidery Hoop/Frame sensor detected OK");
                returnFromSubroutine(1L); // 1 = hoop detected
                executed++; totalSteps++;
                continue;
            }
            if (addrEmbLookahead != 0 && pc == addrEmbLookahead) {
                // Fast-path 10-stitch speed lookahead during VP3 design loading (20x faster preview!)
                returnFromSubroutine(0x24L);
                executed++; totalSteps++;
                continue;
            }
            if (addrEmbOutline != 0 && pc == addrEmbOutline) {
                // Bit-identical native acceleration of emb_ui_ffeb4a96 (60x64 4-neighbor outline filter)
                int outlineMode = (int) (readReg32(regR1) & 0xFF);
                int slot = (int) (readReg32(rxLang.getRegister("R2")) & 0xFF);
                byte[] fb = shared.getVar(ramSpace, addrLcdFb, 1024, false, Reason.INSPECT);
                byte[] out = new byte[480];
                for (int x = 0; x < 60; x++) {
                    for (int y = 0; y < 64; y++) {
                        int p = (fb[(y >> 3) * 128 + x] >> (y & 7)) & 1;
                        if (p == 0) continue;
                        boolean keep;
                        if (outlineMode == 0 || y == 0) {
                            keep = true;
                        } else {
                            int up    = (fb[((y - 1) >> 3) * 128 + x] >> ((y - 1) & 7)) & 1;
                            int down  = (y < 63) ? ((fb[((y + 1) >> 3) * 128 + x] >> ((y + 1) & 7)) & 1) : 0;
                            int left  = (x > 0) ? ((fb[(y >> 3) * 128 + (x - 1)] >> (y & 7)) & 1) : 0;
                            int right = (fb[(y >> 3) * 128 + (x + 1)] >> (y & 7)) & 1;
                            keep = (up == 0 || down == 0 || left == 0 || right == 0);
                        }
                        if (keep) out[(y >> 3) * 60 + x] |= (byte) (1 << (y & 7));
                    }
                }
                long baseA = 0x00018022L + slot * 0x1E0L;
                long baseB = 0x00018202L + slot * 0x1E0L;
                byte[] bufB = shared.getVar(ramSpace, baseB, 480, false, Reason.INSPECT);
                for (int k = 0; k < 480; k++) bufB[k] |= out[k];
                shared.setVar(ramSpace, baseB, 480, false, bufB);
                shared.setVar(ramSpace, baseA, 480, false, bufB);
                writeU8(0x000183E2L + slot, 0);
                writeU8(0x000183E3L + slot, 0);
                returnFromSubroutine(null);
                executed++; totalSteps++;
                continue;
            }
            if (addrEmbScale != 0 && pc == addrEmbScale) {
                // Bit-identical acceleration of emb_ui_ffeb569d (VP3 preview stitch scaling)
                long pX = readReg32(regR1);
                long pY = readReg32(rxLang.getRegister("R2"));
                int sx = readU8(0x00012AE7L);
                int sy = readU8(0x00012AE6L);
                int accX = (int) readU32(0x000183E4L);
                int accY = (int) readU32(0x000183E8L);
                short dx = (short) (readU8(pX) | (readU8(pX + 1) << 8));
                short dy = (short) (readU8(pY) | (readU8(pY + 1) << 8));
                int oldX = sx * accX;
                accX += dx;
                short ndx = (short) ((sx * accX) / 100 - oldX / 100);
                int oldY = sy * accY;
                accY += dy;
                short ndy = (short) ((sy * accY) / 100 - oldY / 100);
                byte[] axB = ByteBuffer.allocate(4).order(ByteOrder.LITTLE_ENDIAN).putInt(accX).array();
                byte[] ayB = ByteBuffer.allocate(4).order(ByteOrder.LITTLE_ENDIAN).putInt(accY).array();
                shared.setVar(ramSpace, 0x000183E4L, 4, false, axB);
                shared.setVar(ramSpace, 0x000183E8L, 4, false, ayB);
                writeU16(pX, ndx & 0xFFFF);
                writeU16(pY, ndy & 0xFFFF);
                returnFromSubroutine(null);
                executed++; totalSteps++;
                continue;
            }
            if (addrEmbRotate != 0 && pc == addrEmbRotate) {
                // Bit-identical acceleration of emb_ui_ffeb5756 (VP3 preview 90-deg rotation & mirror)
                long pX = readReg32(regR1);
                long pY = readReg32(rxLang.getRegister("R2"));
                int x = (short) (readU8(pX) | (readU8(pX + 1) << 8));
                int y = (short) (readU8(pY) | (readU8(pY + 1) << 8));
                int mode = readU8(0x00012A9EL);
                if (mode >= 4 && mode <= 7) x = -x;
                int nx = x, ny = y;
                switch (mode) {
                    case 0: case 4: nx = -x; ny = -y; break;
                    case 1: case 7: nx = -y; ny =  x; break;
                    case 2: case 6: nx =  x; ny =  y; break;
                    case 3: case 5: nx =  y; ny = -x; break;
                }
                writeU16(pX, nx & 0xFFFF);
                writeU16(pY, ny & 0xFFFF);
                returnFromSubroutine(null);
                executed++; totalSteps++;
                continue;
            }
            if (pc == addrDfClose || pc == addrDfInit || pc == addrDelayMs
                || pc == addrUsbDelay1 || pc == addrUsbDelay2) {
                returnFromSubroutine(null);
                executed++; totalSteps++;
                continue;
            }
            if (pc == addrLcdFlush) {
                // Capture 128x64 monochrome LCD framebuffer directly & return immediately!
                byte[] fb = shared.getVar(ramSpace, addrLcdFb, 1024, false, Reason.INSPECT);
                System.arraycopy(fb, 0, latestLcd, 0, 1024);
                lcdFlushCount++;
                if (lcdFlushCount <= 5) {
                    logEvent("LCD frame #" + lcdFlushCount + " flushed");
                }
                returnFromSubroutine(null);
                executed++; totalSteps++;
                continue;
            }

            // Periodic CMT0 system tick
            if ((totalSteps % 1200) == 0) {
                simulateCmt0Tick();
            }

            try {
                thread.stepInstruction();
            } catch (Exception ex) {
                runtimeError = String.format("Instruction execution error at 0x%08X: %s", pc, ex.getMessage());
                logEvent("ERROR: " + runtimeError);
                return false;
            }
            executed++;
            totalSteps++;
        }

        // Also mirror live framebuffer periodically even between explicit flushes
        byte[] fb = shared.getVar(ramSpace, addrLcdFb, 1024, false, Reason.INSPECT);
        System.arraycopy(fb, 0, latestLcd, 0, 1024);

        long ns = System.nanoTime() - t0;
        if (ns > 0) instPerSec = (executed * 1_000_000_000L) / ns;
        return true;
    }

    boolean isSafeToFlash() {
        return fw.errors.isEmpty()
            && reachedInitsct
            && reachedMain
            && lcdFlushCount > 0
            && fatalHaltCode < 0
            && exceptionPc == 0
            && runtimeError == null
            && !stackOverflow;
    }

    void saveLcdPng(Path outPath) throws IOException {
        int scale = 4;
        BufferedImage img = new BufferedImage(128 * scale, 64 * scale, BufferedImage.TYPE_INT_RGB);
        int bg = 0xCBE8F2; // backlit pale blue-cyan LCD
        int fg = 0x102840; // crisp dark navy LCD pixels
        for (int y = 0; y < 64; y++) {
            int page = y / 8, bit = y % 8;
            for (int x = 0; x < 128; x++) {
                boolean on = ((latestLcd[page * 128 + x] >> bit) & 1) != 0;
                int rgb = on ? fg : bg;
                for (int dy = 0; dy < scale; dy++) {
                    for (int dx = 0; dx < scale; dx++) {
                        img.setRGB(x * scale + dx, y * scale + dy, rgb);
                    }
                }
            }
        }
        ImageIO.write(img, "png", outPath.toFile());
    }

    String renderAsciiLcd() {
        StringBuilder sb = new StringBuilder();
        sb.append("+" + "-".repeat(128) + "+\n");
        for (int y = 0; y < 64; y += 2) {
            sb.append("|");
            int p0 = y / 8, b0 = y % 8;
            int p1 = (y + 1) / 8, b1 = (y + 1) % 8;
            for (int x = 0; x < 128; x++) {
                boolean top = ((latestLcd[p0 * 128 + x] >> b0) & 1) != 0;
                boolean bot = ((latestLcd[p1 * 128 + x] >> b1) & 1) != 0;
                sb.append(top && bot ? '█' : top ? '▀' : bot ? '▄' : ' ');
            }
            sb.append("|\n");
        }
        sb.append("+" + "-".repeat(128) + "+\n");
        return sb.toString();
    }

    String buildStateJson() {
        String fbB64 = Base64.getEncoder().encodeToString(latestLcd);
        int opMode = readU8(addrOpMode);
        int hoopIdx = readU8(addrHoopIdx);
        int embScr = readU8(addrEmbScreen);
        int bootFlags = readU8(addrBootFlags);
        boolean beepNow = (System.currentTimeMillis() - lastBuzzerMs) < 180;

        StringBuilder sb = new StringBuilder();
        sb.append("{");
        sb.append("\"file\":\"").append(esc(firmwarePath.getFileName().toString())).append("\",");
        sb.append("\"header\":\"").append(esc(fw.header)).append("\",");
        sb.append("\"version\":\"").append(esc(fw.versionStr)).append("\",");
        sb.append("\"safe\":").append(isSafeToFlash()).append(",");
        sb.append("\"paused\":").append(paused).append(",");
        sb.append("\"steps\":").append(totalSteps).append(",");
        sb.append("\"instPerSec\":").append(instPerSec).append(",");
        sb.append("\"pc\":\"").append(String.format("0x%08X", lastPc)).append("\",");
        sb.append("\"sp\":\"").append(String.format("0x%08X", lastSp)).append("\",");
        sb.append("\"minSp\":\"").append(String.format("0x%08X", minSpSeen)).append("\",");
        sb.append("\"opMode\":").append(opMode).append(",");
        sb.append("\"embActive\":").append(readU8(0x00001EE0L) != 0).append(",");
        sb.append("\"embUnitAttached\":").append(embUnitAttached).append(",");
        sb.append("\"carriageX\":").append(carriageX).append(",");
        sb.append("\"carriageY\":").append(carriageY).append(",");
        sb.append("\"hoopIdx\":").append(hoopIdx).append(",");
        sb.append("\"embScreen\":").append(embScr).append(",");
        sb.append("\"bootFlags\":").append(bootFlags).append(",");
        sb.append("\"lcdFlushes\":").append(lcdFlushCount).append(",");
        sb.append("\"mainLoops\":").append(mainLoopCount).append(",");
        sb.append("\"buzzerCount\":").append(buzzerCount).append(",");
        sb.append("\"beepNow\":").append(beepNow).append(",");
        sb.append("\"pedalAdc\":").append(footPedalAdc).append(",");
        sb.append("\"checks\":{");
        sb.append("\"checksumsOk\":").append(fw.badChecksums == 0).append(",");
        sb.append("\"bootloaderProtected\":").append(fw.bootloaderViolations == 0).append(",");
        sb.append("\"resetVectorOk\":").append(fw.resetVector == 0xFFE00000L).append(",");
        sb.append("\"mdeAndIdOk\":").append(fw.mdeOk && fw.idCodeUnlocked).append(",");
        sb.append("\"reachedInitsct\":").append(reachedInitsct).append(",");
        sb.append("\"reachedMain\":").append(reachedMain).append(",");
        sb.append("\"reachedMainLoop\":").append(reachedMainLoop).append(",");
        sb.append("\"noExceptions\":").append(exceptionPc == 0 && fatalHaltCode < 0 && runtimeError == null).append(",");
        sb.append("\"stackOk\":").append(!stackOverflow).append(",");
        sb.append("\"lcdActive\":").append(lcdFlushCount > 0);
        sb.append("},");
        sb.append("\"runtimeError\":").append(runtimeError == null ? "null" : "\"" + esc(runtimeError) + "\"").append(",");
        sb.append("\"lcdBase64\":\"").append(fbB64).append("\",");
        sb.append("\"log\":[");
        int k = 0;
        for (String line : eventLog) {
            if (k++ > 0) sb.append(",");
            sb.append("\"").append(esc(line)).append("\"");
        }
        sb.append("]}");
        return sb.toString();
    }

    static String esc(String s) {
        return s.replace("\\", "\\\\").replace("\"", "\\\"").replace("\n", " ");
    }

    void startWebServer(int port, Path uiHtmlPath) throws Exception {
        running = true;
        // Background CPU emulation thread (~60 Hz batching)
        Thread cpuThread = new Thread(() -> {
            while (running) {
                if (!paused) {
                    // Burst-step while loading/rasterizing a multi-thousand-stitch VP3 design
                    boolean vp3Busy = (lastPc >= 0xFFE9944DL && lastPc < 0xFFEB5900L);
                    stepBatch(vp3Busy ? 120000 : 25000);
                    try { Thread.sleep(vp3Busy ? 1 : 15); } catch (InterruptedException ignored) {}
                } else {
                    try { Thread.sleep(25); } catch (InterruptedException ignored) {}
                }
            }
        }, "RX63N-CPU");
        cpuThread.setDaemon(true);
        cpuThread.start();

        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", port), 0);

        server.createContext("/", ex -> {
            byte[] html = Files.readAllBytes(uiHtmlPath);
            ex.getResponseHeaders().set("Content-Type", "text/html; charset=utf-8");
            ex.sendResponseHeaders(200, html.length);
            try (OutputStream os = ex.getResponseBody()) { os.write(html); }
        });

        server.createContext("/api/state", ex -> {
            byte[] json = buildStateJson().getBytes(StandardCharsets.UTF_8);
            ex.getResponseHeaders().set("Content-Type", "application/json");
            ex.getResponseHeaders().set("Cache-Control", "no-store");
            ex.sendResponseHeaders(200, json.length);
            try (OutputStream os = ex.getResponseBody()) { os.write(json); }
        });

        server.createContext("/api/key", ex -> {
            String body = new String(ex.getRequestBody().readAllBytes(), StandardCharsets.UTF_8);
            // Expected query or body: col=1&bit=0&down=1
            Map<String, String> kv = parseForm(body);
            int col = Integer.parseInt(kv.getOrDefault("col", "1"));
            int bit = Integer.parseInt(kv.getOrDefault("bit", "0"));
            boolean down = "1".equals(kv.getOrDefault("down", "1"));
            if (col >= 0 && col < 8 && bit >= 0 && bit < 8) {
                synchronized (keyCols) {
                    if (down) keyCols[col] |= (1 << bit);
                    else      keyCols[col] &= ~(1 << bit);
                }
                logEvent(String.format("Key col=%d bit=%d (code=%d) %s",
                    col, bit, (col - 1) * 8 + bit + 1, down ? "DOWN" : "UP"));
            }
            sendOk(ex, "{\"ok\":true}");
        });

        server.createContext("/api/pedal", ex -> {
            Map<String, String> kv = parseForm(new String(ex.getRequestBody().readAllBytes(), StandardCharsets.UTF_8));
            footPedalAdc = Math.max(0, Math.min(1023, Integer.parseInt(kv.getOrDefault("adc", "1023"))));
            sendOk(ex, "{\"ok\":true}");
        });

        server.createContext("/api/speed", ex -> {
            Map<String, String> kv = parseForm(new String(ex.getRequestBody().readAllBytes(), StandardCharsets.UTF_8));
            speedSliderAdc = Math.max(0, Math.min(1023, Integer.parseInt(kv.getOrDefault("adc", "512"))));
            sendOk(ex, "{\"ok\":true}");
        });

        server.createContext("/api/sensor", ex -> {
            Map<String, String> kv = parseForm(new String(ex.getRequestBody().readAllBytes(), StandardCharsets.UTF_8));
            String name = kv.getOrDefault("name", "");
            boolean on = "1".equals(kv.getOrDefault("on", "0"));
            synchronized (SewingEmulator.this) {
                if ("winder".equals(name)) {
                    int v = readU8(0x0008C047L) & 0x3F;
                    // SPDT switch: engaged = bit6=1, bit7=0 (0x40); normal = bit7=1, bit6=0 (0x80)
                    writeU8(0x0008C047L, on ? (v | 0x40) : (v | 0x80));
                    logEvent("Sensor SW Winder -> " + (on ? "ENGAGED" : "OFF"));
                } else if ("lifter".equals(name)) {
                    int v = readU8(0x0008C04CL);
                    writeU8(0x0008C04CL, on ? (v | 0x02) : (v & ~0x02));
                    logEvent("Sensor Presser Foot Lifter -> " + (on ? "UP" : "DOWN"));
                }
            }
            sendOk(ex, "{\"ok\":true}");
        });

        server.createContext("/api/reset", ex -> {
            Map<String, String> kv = parseForm(new String(ex.getRequestBody().readAllBytes(), StandardCharsets.UTF_8));
            boolean factory = "1".equals(kv.getOrDefault("factory", "0"));
            boolean emb = "1".equals(kv.getOrDefault("emb", embUnitAttached ? "1" : "0"));
            try {
                reload(factory, emb);
                paused = false;
                sendOk(ex, "{\"ok\":true}");
            } catch (Exception e) {
                sendOk(ex, "{\"ok\":false,\"error\":\"" + esc(e.getMessage()) + "\"}");
            }
        });

        server.createContext("/api/pause", ex -> {
            Map<String, String> kv = parseForm(new String(ex.getRequestBody().readAllBytes(), StandardCharsets.UTF_8));
            paused = "1".equals(kv.getOrDefault("paused", paused ? "0" : "1"));
            sendOk(ex, "{\"paused\":" + paused + "}");
        });

        server.start();
        System.out.println("==================================================================");
        System.out.println("  RX63N Sewing Machine Live Emulator running!");
        System.out.println("  Firmware : " + firmwarePath);
        System.out.println("  Open UI  : http://127.0.0.1:" + port + "/");
        System.out.println("  Press Ctrl+C to stop.");
        System.out.println("==================================================================");
        Thread.currentThread().join();
    }

    static void sendOk(HttpExchange ex, String json) throws IOException {
        byte[] b = json.getBytes(StandardCharsets.UTF_8);
        ex.getResponseHeaders().set("Content-Type", "application/json");
        ex.sendResponseHeaders(200, b.length);
        try (OutputStream os = ex.getResponseBody()) { os.write(b); }
    }

    static Map<String, String> parseForm(String s) {
        Map<String, String> m = new HashMap<>();
        for (String part : s.split("&")) {
            int eq = part.indexOf('=');
            if (eq > 0) m.put(part.substring(0, eq), part.substring(eq + 1));
        }
        return m;
    }

    public static void main(String[] args) throws Exception {
        boolean checkOnly = false;
        boolean embBoot = false;
        int port = 8765;
        int maxSteps = 1_500_000;
        Path fwPath = null;
        Path pngOut = null;

        for (int i = 0; i < args.length; i++) {
            if ("--check".equals(args[i])) checkOnly = true;
            else if ("--emb".equals(args[i]) || "--embroidery".equals(args[i])) embBoot = true;
            else if ("--port".equals(args[i]) && i + 1 < args.length) port = Integer.parseInt(args[++i]);
            else if ("--steps".equals(args[i]) && i + 1 < args.length) maxSteps = Integer.parseInt(args[++i]);
            else if ("--png".equals(args[i]) && i + 1 < args.length) pngOut = Path.of(args[++i]);
            else if (fwPath == null) fwPath = Path.of(args[i]);
        }
        if (fwPath == null) {
            System.err.println("Usage: SewingEmulator [--check] [--emb] [--port 8765] [--png out.png] <firmware.lof|firmware.bin>");
            System.exit(2);
        }

        SewingEmulator emu = new SewingEmulator(fwPath);
        if (embBoot) emu.reload(false, true);

        if (checkOnly) {
            System.out.println("=== RX63N Sewing Machine Pre-Flash Verification ===");
            System.out.println("File         : " + fwPath);
            System.out.println("Header       : " + emu.fw.header);
            System.out.println("Version      : " + emu.fw.versionStr);
            System.out.printf ("Reset Vector : 0x%08X  |  S3 Records: %d%n", emu.fw.resetVector, emu.fw.s3Records);
            System.out.printf ("Bootloader   : %s  |  Checksums: %s  |  MDE/ID: %s%n",
                emu.fw.bootloaderViolations == 0 ? "PROTECTED (no writes >= 0xFFFDC000)" : "VIOLATION!",
                emu.fw.badChecksums == 0 ? "OK" : emu.fw.badChecksums + " BAD",
                (emu.fw.mdeOk && emu.fw.idCodeUnlocked) ? "OK (LE, Unlocked)" : "MODIFIED!");

            long t0 = System.currentTimeMillis();
            int chunk = 50000;
            while (emu.totalSteps < maxSteps) {
                if (!emu.stepBatch(chunk)) break;
                if (emu.reachedMainLoop && emu.lcdFlushCount >= 10 && emu.mainLoopCount >= 20) break;
            }
            long dt = System.currentTimeMillis() - t0;

            System.out.printf ("Boot Test    : %d steps in %d ms (%.0f inst/s)%n",
                emu.totalSteps, dt, emu.totalSteps * 1000.0 / Math.max(1, dt));
            System.out.printf ("Milestones   : _INITSCT=%s | main()=%s | superloop=%s (%d iters) | LCD flushes=%d%n",
                emu.reachedInitsct, emu.reachedMain, emu.reachedMainLoop, emu.mainLoopCount, emu.lcdFlushCount);
            System.out.printf ("Stack Safety : final SP=0x%08X, min SP=0x%08X (safe floor 0x%08X) -> %s%n",
                emu.lastSp, emu.minSpSeen, emu.stackMinSafe, emu.stackOverflow ? "OVERFLOW!" : "OK");
            if (!emu.fw.errors.isEmpty()) {
                for (String e : emu.fw.errors) System.out.println("  [ERROR] " + e);
            }
            if (emu.runtimeError != null) {
                System.out.println("  [RUNTIME ERROR] " + emu.runtimeError);
            }

            if (pngOut != null) {
                emu.saveLcdPng(pngOut);
                System.out.println("Saved LCD screenshot: " + pngOut);
            }
            System.out.println("\nRendered 128x64 LCD Screen:");
            System.out.print(emu.renderAsciiLcd());

            boolean pass = emu.isSafeToFlash();
            System.out.println("\nVERDICT: " + (pass ? "PASS — Firmware booted cleanly and passed all pre-flash safety checks."
                                                       : "FAIL — DO NOT FLASH! Fix errors above first."));
            System.exit(pass ? 0 : 1);
        } else {
            Path classDir = Path.of(SewingEmulator.class.getProtectionDomain().getCodeSource().getLocation().toURI());
            if (!Files.isDirectory(classDir)) classDir = classDir.getParent();
            Path uiHtml = classDir.resolve("ui.html");
            if (!Files.exists(uiHtml)) {
                uiHtml = fwPath.toAbsolutePath().getParent().resolve("emulator/ui.html");
            }
            if (!Files.exists(uiHtml)) {
                uiHtml = Path.of("emulator/ui.html");
            }
            emu.startWebServer(port, uiHtml);
        }
    }
}
