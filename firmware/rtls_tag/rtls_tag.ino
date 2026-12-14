/*
  CROIS RTLS PoC - Robot Node (Tag) firmware v2 for MaUWB ESP32-S3 (ESP32-S3 AT UWB Pro with Display v1.0)

  Based on Makerfabs MaUWB_ESP32S3-with-STM32-AT-Command
    commit 34da49feb94065527f1053906816d27216b1d500, example/Firmware V1.1.6 Manual& Demo/esp32s3_at_t0
  UWB module FW v01_01_006 (AT manual v1.1.2).

  What it does
   - Checks the UWB module settings at boot and writes them only if they differ (no AT+RESTORE).
     Tag id TAG_ID, role 0, 6.8M, filter off, CAP TAG_CAP,SLOT_MS,1 (extended packets), RPT 1, PAN.
   - Heartbeat input on HB_PIN (3.3 V logic only! never connect 24 V DO directly; use an isolated DI).
     Every edge (debounced) updates last_edge. Alive = 1 if a valid edge was seen in the last
     HB_TIMEOUT_MS, else 0. For INIT_MS after boot the state is 'U' (unknown / initialising).
   - Every STATUS_MS sends the status with AT+DATA (extended mode), ASCII 12 bytes:
       "<alive>|<boot_id 4 hex>|<seq 5 dec>"   e.g. "1|A3F0|00042"   (alive: 1, 0 or U)
     boot_id is random per boot, seq increments per packet and wraps at 99999.
   - FLASH button (IO0) toggles status transmission on/off (test T06: "status only blocked").
     USB serial: "STATUS ON" / "STATUS OFF" / "INFO"; lines starting with "AT" go to the UWB module.
   - OLED: robot id, heartbeat pin level, last edge age, Alive state, TX state.

  Board: ESP32S3 Dev Module, USB CDC On Boot enabled. Upload through the USB-C port above the RST button.
  Libraries: Adafruit SSD1306, Adafruit GFX.
*/

// ---------------- user config ----------------
#ifndef TAG_ID
#define TAG_ID 0            // R0 -> 0, R1 -> 1, ... (or build with -DTAG_ID=n)
#endif
#define PAN_ID "0000"
#define TAG_CAP 4           // tag capacity (4 robots)
#define SLOT_MS 10          // 6.8M extended packet minimum 10 ms -> 4 x 10 ms = 25 Hz
#define EXT_MODE 1          // extended packets, needed for AT+DATA
#define HB_PIN 7            // heartbeat input (header J1, "IO7"); free pin, not UART/OLED/boot strap
#define HB_DEBOUNCE_MS 20
#define HB_TIMEOUT_MS 2000  // no edge for 2 s -> NOT_ALIVE
#define INIT_MS 2000        // 'U' right after boot
#define STATUS_MS 200       // status packet period
// ---------------------------------------------

#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <Arduino.h>
#include <esp_random.h>

#define SERIAL_LOG Serial
HardwareSerial SERIAL_AT(2);
#define RESET 16
#define IO_RXD2 18
#define IO_TXD2 17
#define I2C_SDA 39
#define I2C_SCL 38
#define BTN_FLASH 0

Adafruit_SSD1306 display(128, 64, &Wire, -1);
bool oled = false;

volatile uint32_t last_edge_ms = 0;
volatile uint32_t edge_count = 0;
volatile uint32_t last_isr_ms = 0;

uint16_t boot_id;
uint32_t status_seq = 0;
bool status_tx = true;
uint32_t boot_ms;
uint32_t data_ok = 0, data_err = 0;

void IRAM_ATTR hb_isr()
{
    uint32_t t = millis();
    if (t - last_isr_ms < HB_DEBOUNCE_MS)
        return;
    last_isr_ms = t;
    last_edge_ms = t;
    edge_count++;
}

char alive_char()
{
    uint32_t t = millis();
    if (t - boot_ms < INIT_MS)
        return 'U';
    uint32_t le = last_edge_ms;
    if (edge_count > 0 && t - le <= HB_TIMEOUT_MS)
        return '1';
    return '0';
}

String sendData(const String &command, const int timeout, bool debug)
{
    String response = "";
    SERIAL_LOG.println(command);
    SERIAL_AT.println(command);
    unsigned long t = millis();
    while (millis() - t < (unsigned long)timeout)
        while (SERIAL_AT.available())
            response += (char)SERIAL_AT.read();
    if (debug)
        SERIAL_LOG.println(response);
    return response;
}

void configure_uwb()
{
    String wantCfg = String("AT+GETCFG=") + TAG_ID + ",0,1,0";
    String wantCap = String("AT+GETCAP=") + TAG_CAP + "," + SLOT_MS + "," + EXT_MODE;
    String wantPan = String("AT+GETPAN=") + PAN_ID;
    sendData("AT?", 500, true);
    String cfg = sendData("AT+GETCFG?", 500, true);
    String cap = sendData("AT+GETCAP?", 500, true);
    String pan = sendData("AT+GETPAN?", 500, true);
    String rpt = sendData("AT+GETRPT?", 500, true);
    if (cfg.indexOf(wantCfg) >= 0 && cap.indexOf(wantCap) >= 0 && pan.indexOf(wantPan) >= 0 && rpt.indexOf("AT+GETRPT=1") >= 0)
    {
        SERIAL_LOG.println(F("UWB settings already match, no write"));
        return;
    }
    SERIAL_LOG.println(F("UWB settings differ, writing"));
    sendData(String("AT+SETCFG=") + TAG_ID + ",0,1,0", 500, true);
    sendData(String("AT+SETCAP=") + TAG_CAP + "," + SLOT_MS + "," + EXT_MODE, 500, true);
    sendData("AT+SETRPT=1", 500, true);
    sendData(String("AT+SETPAN=") + PAN_ID, 500, true);
    sendData("AT+SAVE", 500, true);
    sendData("AT+RESTART", 2000, true);
}

void draw()
{
    if (!oled)
        return;
    char a = alive_char();
    uint32_t le = last_edge_ms;
    display.clearDisplay();
    display.setTextColor(SSD1306_WHITE);
    display.setTextSize(2);
    display.setCursor(0, 0);
    display.print("R");
    display.print(TAG_ID);
    display.setCursor(48, 0);
    display.print(a == '1' ? "ALIVE" : a == '0' ? "NOT" : "UNK");
    display.setTextSize(1);
    display.setCursor(0, 22);
    display.printf("HB IO%d=%d edges %lu", HB_PIN, digitalRead(HB_PIN), (unsigned long)edge_count);
    display.setCursor(0, 34);
    if (edge_count)
        display.printf("last edge %lums ago", (unsigned long)(millis() - le));
    else
        display.print("no edge yet");
    display.setCursor(0, 46);
    display.printf("TX %s #%05lu", status_tx ? "ON " : "OFF", (unsigned long)status_seq);
    display.setCursor(0, 56);
    display.printf("boot %04X ok%lu er%lu", boot_id, (unsigned long)data_ok, (unsigned long)data_err);
    display.display();
}

void setup()
{
    boot_ms = millis();
    boot_id = (uint16_t)(esp_random() & 0xFFFF);
    pinMode(RESET, OUTPUT);
    digitalWrite(RESET, HIGH);
    pinMode(HB_PIN, INPUT_PULLDOWN);
    pinMode(BTN_FLASH, INPUT_PULLUP);
    attachInterrupt(digitalPinToInterrupt(HB_PIN), hb_isr, CHANGE);

    SERIAL_LOG.begin(250000);
    SERIAL_AT.begin(115200, SERIAL_8N1, IO_RXD2, IO_TXD2);
    Wire.begin(I2C_SDA, I2C_SCL);
    delay(500);
    oled = display.begin(SSD1306_SWITCHCAPVCC, 0x3C);
    SERIAL_LOG.printf("CROIS RTLS tag v2 TAG_ID=%d boot_id=%04X HB_PIN=%d\n", TAG_ID, boot_id, HB_PIN);
    configure_uwb();
    boot_ms = millis(); // INIT window starts after the module is configured
}

String usb_line = "", at_line = "";
uint32_t last_status = 0, last_draw = 0, btn_down = 0;
bool btn_prev = true;

void handle_usb_cmd(String cmd)
{
    cmd.trim();
    if (cmd.equalsIgnoreCase("STATUS OFF"))
        status_tx = false;
    else if (cmd.equalsIgnoreCase("STATUS ON"))
        status_tx = true;
    else if (cmd.equalsIgnoreCase("INFO"))
        ;
    else if (cmd.startsWith("AT"))
    {
        SERIAL_AT.println(cmd);
        return;
    }
    SERIAL_LOG.printf("INFO tag=%d boot=%04X alive=%c tx=%d seq=%lu edges=%lu hb=%d data_ok=%lu data_err=%lu\n",
                      TAG_ID, boot_id, alive_char(), status_tx, (unsigned long)status_seq,
                      (unsigned long)edge_count, digitalRead(HB_PIN), (unsigned long)data_ok, (unsigned long)data_err);
}

void loop()
{
    uint32_t t = millis();
    while (SERIAL_LOG.available() > 0)
    {
        char c = SERIAL_LOG.read();
        if (c == '\n' || c == '\r')
        {
            if (usb_line.length())
                handle_usb_cmd(usb_line);
            usb_line = "";
        }
        else
            usb_line += c;
    }
    while (SERIAL_AT.available() > 0)
    {
        char c = SERIAL_AT.read();
        if (c == '\r')
            continue;
        if (c == '\n')
        {
            if (at_line == "OK")
                data_ok++;
            else if (at_line.indexOf("ERR") >= 0)
                data_err++;
            SERIAL_LOG.println(at_line);
            at_line = "";
        }
        else if (at_line.length() < 300)
            at_line += c;
    }
    // FLASH button: toggle status transmission
    bool b = digitalRead(BTN_FLASH);
    if (btn_prev && !b)
        btn_down = t;
    if (!btn_prev && b && t - btn_down > 50)
    {
        status_tx = !status_tx;
        SERIAL_LOG.printf("STATUS TX %s (button)\n", status_tx ? "ON" : "OFF");
    }
    btn_prev = b;

    if (t - last_status >= STATUS_MS)
    {
        last_status = t;
        if (status_tx)
        {
            char payload[16];
            snprintf(payload, sizeof(payload), "%c|%04X|%05lu", alive_char(), boot_id, (unsigned long)status_seq);
            SERIAL_AT.printf("AT+DATA=%d,%s\r\n", (int)strlen(payload), payload);
            status_seq = (status_seq + 1) % 100000;
        }
    }
    if (t - last_draw >= 250)
    {
        last_draw = t;
        draw();
    }
}
