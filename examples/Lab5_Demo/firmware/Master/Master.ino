
#include <LiquidCrystal.h>

LiquidCrystal lcd(13, 12, 11, 10, 9, 8);

const int BTN1 = A0;
const int BTN2 = A1;
const int BTN3 = A2;

void setup() {
  Serial.begin(9600);
  pinMode(BTN1, INPUT);
  pinMode(BTN2, INPUT);
  pinMode(BTN3, INPUT);

  lcd.begin(16, 2);
  lcd.setCursor(0, 0);
  lcd.print("UTM BTD Lab 5");
  lcd.setCursor(0, 1);
  lcd.print("Apasa buton...");

  Serial.println("UTM BTD Lab 5 - Master Ready");
}

void requestChannel(char cmd) {
  Serial.write(cmd);
  unsigned long t0 = millis();
  String reply = "";
  while (millis() - t0 < 500) {
    if (Serial.available() > 0) {
      char c = Serial.read();
      if (c == '\n') break;
      if (c != '\r') reply += c;
    }
  }
  if (reply.length() > 0) {
    lcd.clear();
    lcd.setCursor(0, 0);
    lcd.print("UTM BTD Lab 5");
    lcd.setCursor(0, 1);
    lcd.print(reply);
  }
}

void loop() {
  if (digitalRead(BTN1) == HIGH) {
    requestChannel('1');
    delay(250);
  } else if (digitalRead(BTN2) == HIGH) {
    requestChannel('2');
    delay(250);
  } else if (digitalRead(BTN3) == HIGH) {
    requestChannel('3');
    delay(250);
  }
}
