/*
  CROIS RTLS PoC - Tag (Node) sketch for MaUWB ESP32-S3
  Based on Makerfabs MaUWB_ESP32S3-with-STM32-AT-Command
    commit 34da49feb94065527f1053906816d27216b1d500
    example/Firmware V1.1.6 Manual& Demo/esp32s3_at_t0/esp32s3_at_t0.ino
  Changes from vendor example:
    - Tag ID / PAN / capacity as #defines at the top (TAG_ID 0 = R0)
    - No AT+RESTORE on boot. The UWB module settings are read first and
      only written (SET + SAVE + RESTART) when they differ.
    - OLED shows "R<ID>"
  Board: ESP32S3 Dev Module. Upload through the LEFT USB-C (ESP32-S3 native USB).
  Libraries: Adafruit SSD1306, Adafruit GFX
*/

// User config ------------------------------------------------------
#define TAG_ID 0          // R0 -> UWB tag id 0
#define PAN_ID "0000"     // must match anchors
#define TAG_CAP 64        // tag capacity (anchors use 64,10,1)
#define SLOT_MS 10
#define EXT_MODE 1
// ------------------------------------------------------------------

#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <Arduino.h>

#define SERIAL_LOG Serial
HardwareSerial SERIAL_AT(2);

#define RESET 16
#define IO_RXD2 18
#define IO_TXD2 17
#define I2C_SDA 39
#define I2C_SCL 38

Adafruit_SSD1306 display(128, 64, &Wire, -1);

String sendData(const String &command, const int timeout, bool debug)
{
    String response = "";
    SERIAL_LOG.println(command);
    SERIAL_AT.println(command);
    unsigned long t = millis();
    while (millis() - t < (unsigned long)timeout)
    {
        while (SERIAL_AT.available())
            response += (char)SERIAL_AT.read();
    }
    if (debug)
        SERIAL_LOG.println(response);
    return response;
}

void showStatus(const String &line2)
{
    display.clearDisplay();
    display.setTextColor(SSD1306_WHITE);
    display.setTextSize(1);
    display.setCursor(0, 0);
    display.println(F("CROIS RTLS Tag"));
    display.setTextSize(3);
    display.setCursor(0, 16);
    display.println(String("R") + TAG_ID);
    display.setTextSize(1);
    display.setCursor(0, 48);
    display.println(line2);
    display.display();
}

void setup()
{
    pinMode(RESET, OUTPUT);
    digitalWrite(RESET, HIGH);

    SERIAL_LOG.begin(250000);
    SERIAL_AT.begin(115200, SERIAL_8N1, IO_RXD2, IO_TXD2);
    Wire.begin(I2C_SDA, I2C_SCL);
    delay(1000);

    bool oled = display.begin(SSD1306_SWITCHCAPVCC, 0x3C);
    if (!oled)
        SERIAL_LOG.println(F("SSD1306 allocation failed"));
    else
        showStatus("checking UWB...");

    SERIAL_LOG.println(String("CROIS RTLS tag sketch, TAG_ID=") + TAG_ID);

    String wantCfg = String("AT+GETCFG=") + TAG_ID + ",0,1,0";
    String wantCap = String("AT+GETCAP=") + TAG_CAP + "," + SLOT_MS + "," + EXT_MODE;
    String wantPan = String("AT+GETPAN=") + PAN_ID;
    String wantRpt = "AT+GETRPT=1";

    sendData("AT?", 1000, true);
    String cfg = sendData("AT+GETCFG?", 1000, true);
    String cap = sendData("AT+GETCAP?", 1000, true);
    String pan = sendData("AT+GETPAN?", 1000, true);
    String rpt = sendData("AT+GETRPT?", 1000, true);

    bool same = cfg.indexOf(wantCfg) >= 0 && cap.indexOf(wantCap) >= 0 &&
                pan.indexOf(wantPan) >= 0 && rpt.indexOf(wantRpt) >= 0;

    if (same)
    {
        SERIAL_LOG.println(F("UWB settings already match, no write"));
        if (oled) showStatus(String("PAN ") + PAN_ID + "  OK");
    }
    else
    {
        SERIAL_LOG.println(F("UWB settings differ, writing"));
        if (oled) showStatus("writing config...");
        sendData(String("AT+SETCFG=") + TAG_ID + ",0,1,0", 1000, true);
        sendData(String("AT+SETCAP=") + TAG_CAP + "," + SLOT_MS + "," + EXT_MODE, 1000, true);
        sendData("AT+SETRPT=1", 1000, true);
        sendData(String("AT+SETPAN=") + PAN_ID, 1000, true);
        sendData("AT+SAVE", 1000, true);
        sendData("AT+RESTART", 2000, true);
        if (oled) showStatus(String("PAN ") + PAN_ID + "  SET");
    }
}

String line = "";

void loop()
{
    // USB serial <-> UWB AT bridge (for debugging)
    while (SERIAL_LOG.available() > 0)
        SERIAL_AT.write(SERIAL_LOG.read());
    while (SERIAL_AT.available() > 0)
    {
        char c = SERIAL_AT.read();
        if (c == '\r')
            continue;
        if (c == '\n')
        {
            SERIAL_LOG.println(line);
            line = "";
        }
        else
            line += c;
    }
}
