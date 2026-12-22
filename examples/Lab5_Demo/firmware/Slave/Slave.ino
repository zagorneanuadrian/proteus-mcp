
void setup() {
  Serial.begin(9600);
}

void loop() {
  if (Serial.available() > 0) {
    char cmd = Serial.read();
    int raw = 0;
    const char* ch = "A0";
    if (cmd == '1') {
      raw = analogRead(A0);
      ch = "A0";
    } else if (cmd == '2') {
      raw = analogRead(A1);
      ch = "A1";
    } else if (cmd == '3') {
      raw = analogRead(A2);
      ch = "A2";
    } else {
      return;
    }
    float volts = raw * (5.0 / 1023.0);
    Serial.print(ch);
    Serial.print("=");
    Serial.print(volts, 2);
    Serial.println("V");
  }
}
