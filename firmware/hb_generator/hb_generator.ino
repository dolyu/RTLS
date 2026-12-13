/*
  CROIS RTLS PoC - Heartbeat signal generator (test fixture), ESP32-WROOM-32D DevKit.
  Simulates the robot controller DO for tests T05/T06 (3.3 V logic, no isolation needed).

  OUT_PIN (GPIO25) -> tag HB input (MaUWB ESP32-S3 IO7), and GND -> GND.
  Modes: TOGGLE (500 ms ON / 500 ms OFF), HIGH (stuck high), LOW (stuck low).
  Change mode: BOOT button cycles TOGGLE -> HIGH -> LOW, or USB serial 115200 "T", "H", "L", "?".
  Onboard LED (GPIO2) mirrors the output. Every mode change is printed with millis().
  Board: "ESP32 Dev Module".
*/
#define OUT_PIN 25
#define LED_PIN 2
#define BTN_PIN 0
#define HALF_PERIOD_MS 500

enum Mode { TOGGLE, HIGH_, LOW_ };
Mode mode = TOGGLE;
bool level = false;
uint32_t last_toggle = 0, btn_down = 0;
bool btn_prev = true;

const char *name(Mode m) { return m == TOGGLE ? "TOGGLE" : m == HIGH_ ? "HIGH" : "LOW"; }

void out(bool v)
{
    level = v;
    digitalWrite(OUT_PIN, v);
    digitalWrite(LED_PIN, v);
}

void set_mode(Mode m)
{
    mode = m;
    if (m == HIGH_) out(true);
    if (m == LOW_) out(false);
    last_toggle = millis();
    Serial.printf("MODE %s t=%lu\n", name(m), (unsigned long)millis());
}

void setup()
{
    pinMode(OUT_PIN, OUTPUT);
    pinMode(LED_PIN, OUTPUT);
    pinMode(BTN_PIN, INPUT_PULLUP);
    Serial.begin(115200);
    out(false);
    set_mode(TOGGLE);
}

void loop()
{
    uint32_t t = millis();
    while (Serial.available())
    {
        char c = toupper(Serial.read());
        if (c == 'T') set_mode(TOGGLE);
        else if (c == 'H') set_mode(HIGH_);
        else if (c == 'L') set_mode(LOW_);
        else if (c == '?') Serial.printf("MODE %s level=%d t=%lu\n", name(mode), level, (unsigned long)t);
    }
    bool b = digitalRead(BTN_PIN);
    if (btn_prev && !b) btn_down = t;
    if (!btn_prev && b && t - btn_down > 50) set_mode((Mode)((mode + 1) % 3));
    btn_prev = b;
    if (mode == TOGGLE && t - last_toggle >= HALF_PERIOD_MS)
    {
        last_toggle = t;
        out(!level);
    }
}
