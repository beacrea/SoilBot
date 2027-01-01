/*  Soil Moisture Device
    Written by Coty Beasley
    https://coty.design

    Project started: Feb 2019
    Project repo: https://github.com/beacrea/SoilBot
*/
/********************************************************
 Libraries
 *******************************************************/
#include <Wire.h>
#include <LCD.h>
#include <LiquidCrystal_I2C.h>

// Define variables
#define I2C_ADDR          0x27 // Define I2C Address where the PCF8574A is
#define BACKLIGHT_PIN      3
#define En_pin             2
#define Rw_pin             1
#define Rs_pin             0
#define D4_pin             4
#define D5_pin             5
#define D6_pin             6
#define D7_pin             7

// Rather than powering the sensor through the 3.3V or 5V pins,
// we'll use a digital pin to power the sensor. This will
// prevent corrosion of the sensor as it sits in the soil.

const uint8_t soilPin   = A0;
const uint8_t soilPower = 7;

// Last averaged reading (0-1023)
int moistureVal = 0;

/********************************************************
 Calibration
 *******************************************************/
// Bands: > ceiling = overwatered, (thirsty, ceiling] = happy,
// (floor, thirsty] = needs water, <= floor = bone dry.
const int moistureCeiling = 870;
const int moistureThirsty = moistureCeiling * 3 / 4; // 652
const int moistureFloor   = 500;

// Readings averaged per measurement to smooth ADC/sensor noise
const uint8_t SAMPLE_COUNT = 8;

// 15 min between readings
const unsigned long READ_INTERVAL_MS = 15UL * 60UL * 1000UL;

// Initialise the LCD
LiquidCrystal_I2C      lcd(I2C_ADDR, En_pin, Rw_pin, Rs_pin, D4_pin, D5_pin, D6_pin, D7_pin);

// Custom Characters
byte heart[] = {
  B00000,
  B00000,
  B01010,
  B11111,
  B01110,
  B00100,
  B00000,
  B00000
};

byte degree[] = {
  B01110,
  B01010,
  B01110,
  B00000,
  B00000,
  B00000,
  B00000,
  B00000
};

byte flower[] = {
  B01010,
  B01110,
  B11111,
  B01110,
  B00100,
  B00100,
  B01110,
  B01110
};

byte sun[] = {
  B10101,
  B01110,
  B11011,
  B01110,
  B10101,
  B00000,
  B00000,
  B00000
};

byte drop[] = {
  B00100,
  B00100,
  B01110,
  B01110,
  B11111,
  B11111,
  B01110,
  B00000
};

byte cactus[] = {
  B00100,
  B01100,
  B01100,
  B01101,
  B11111,
  B01100,
  B01100,
  B01100
};

byte smile[] = {
  B00000,
  B01110,
  B10101,
  B11111,
  B10101,
  B11011,
  B01110,
  B00000
};

byte bone[] = {
  B00000,
  B01010,
  B01110,
  B00100,
  B00100,
  B01110,
  B01010,
  B00000
};

byte frown[] = {
  B00000,
  B01110,
  B10101,
  B11111,
  B11011,
  B10101,
  B01110,
  B00000
};

byte glassLow[] = {
  B00000,
  B01010,
  B01010,
  B01010,
  B01010,
  B01110,
  B01110,
  B00000
};


/********************************************************
 Setup
 *******************************************************/
void setup()
{
  Serial.begin(9600); // Open serial over USB
  delay(500); // Wait for display to boot up

  pinMode(soilPower, OUTPUT);
  digitalWrite(soilPower, LOW); // Sensor unpowered between reads

  lcd.begin(20, 4);

  // HD44780 has 8 CGRAM slots (0-7). Codes 8-15 mirror 0-7, so bone goes
  // in slot 0 and is drawn via code 8 (lcd.write(0) is ambiguous in C++).
  lcd.createChar(1, heart);
  lcd.createChar(2, glassLow);
  lcd.createChar(3, flower);
  lcd.createChar(4, sun);
  lcd.createChar(5, drop);
  lcd.createChar(6, cactus);
  lcd.createChar(7, smile);
  lcd.createChar(0, bone);

  // Switch on the backlight
  lcd.setBacklightPin(BACKLIGHT_PIN, POSITIVE);
  lcd.setBacklight(HIGH);

  // First line
  lcd.setCursor(0, 0);
  for (int i = 1; i <= 20; i++) {
    lcd.write(4);
  }

  // Second line
  lcd.setCursor(0, 1);
  lcd.print("SoilBot is online ");
  lcd.write(1);
  lcd.print("!");

  // Third line
  lcd.setCursor(0, 2);
  for (int i = 1; i <= 10; i++) {
    lcd.print("-.");
  }

  // Last line
  lcd.setCursor(0, 3);
  for (int i = 1; i <= 20; i++) {
    lcd.write(3);
  }

  // Hold before running
  delay(4000);
}

/********************************************************
 Main Loop
 *******************************************************/
void loop()
{
  // Animation
  runAnimation();
  delay(2000);

  // Run Measurement
  readSoil();
  
  // Display value
  lcd.clear();
  lcd.setCursor(0, 1);
  lcd.print("Moisture: ");
  lcd.print(moistureVal);
  lcd.setCursor(0, 0);
  for (int i = 1; i <= 20; i++) {
    lcd.print("-");
  }
  lcd.setCursor(0, 2);
  translateValue();
  lcd.setCursor(0, 3);
  for (int i = 1; i <= 20; i++) {
    lcd.print("-");
  }

  // Serial output
  Serial.print("Soil Moisture: ");
  Serial.println(moistureVal);
  
  delay(READ_INTERVAL_MS);
}


/********************************************************
 Animation
 *******************************************************/
void runAnimation() {
  // First frame
  lcd.setCursor(0, 0);
  for (int i = 1; i <= 10; i++) {
    lcd.write(5);
    lcd.print(" ");
  }
  lcd.setCursor(0, 1);
  for (int i = 1; i <= 10; i++) {
    lcd.print(" ");
    lcd.write(5);
  }
  lcd.setCursor(0, 2);
  for (int i = 1; i <= 10; i++) {
    lcd.write(5);
    lcd.print(" ");
  }
  lcd.setCursor(0, 3);
  for (int i = 1; i <= 10; i++) {
    lcd.print(" ");
    lcd.write(5);
  }

  // Delay
  delay(1000);

  // Second Frame
  lcd.setCursor(0, 0);
  for (int i = 1; i <= 10; i++) {
    lcd.print(" ");
    lcd.write(5);
  }
  lcd.setCursor(0, 1);
  for (int i = 1; i <= 10; i++) {
    lcd.write(5);
    lcd.print(" ");
  }
  lcd.setCursor(0, 2);
  for (int i = 1; i <= 10; i++) {
    lcd.print(" ");
    lcd.write(5);
  }
  lcd.setCursor(0, 3);
  for (int i = 1; i <= 10; i++) {
    lcd.write(5);
    lcd.print(" ");
  }
}

/********************************************************
 Soil Measurement
 *******************************************************/
int readSoil()
{
  digitalWrite(soilPower, HIGH);
  delay(10); // Let the sensor settle

  long total = 0;
  for (uint8_t i = 0; i < SAMPLE_COUNT; i++) {
    total += analogRead(soilPin);
    delay(2);
  }

  digitalWrite(soilPower, LOW);

  moistureVal = total / SAMPLE_COUNT;
  return moistureVal;
}

/********************************************************
 Result Synthesis
 *******************************************************/
void translateValue() {
  if (moistureVal > moistureCeiling) {
    writeRepeated(5, 3);
    lcd.print(" Too much water!");
  }
  else if (moistureVal > moistureThirsty) {
    writeRepeated(3, 3);
    lcd.print(" Doing great");
  }
  else if (moistureVal > moistureFloor) {
    writeRepeated(2, 3);
    lcd.print(" Need some water");
  }
  else {
    writeRepeated(8, 3);
    lcd.print(" Dry as bones!");
  }
}

void writeRepeated(uint8_t glyph, uint8_t count) {
  for (uint8_t i = 0; i < count; i++) {
    lcd.write(glyph);
  }
}
