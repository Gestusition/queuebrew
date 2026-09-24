// QueueBrew directional counter for Arduino Nano and two HC-SR04 sensors.
// Sensor A is before sensor B along the entering direction.
// A: TRIG D2, ECHO D3. B: TRIG D4, ECHO D5. Both sensors use 5V and GND.

const uint8_t A_TRIG = 2;
const uint8_t A_ECHO = 3;
const uint8_t B_TRIG = 4;
const uint8_t B_ECHO = 5;
const unsigned long SEQUENCE_TIMEOUT_MS = 1500;
const unsigned long DEBOUNCE_MS = 500;
const unsigned long SAMPLE_INTERVAL_MS = 70;
const float NEAR_CM = 60.0;
const float RELEASE_CM = 75.0;

enum Sequence { IDLE, A_FIRST, B_FIRST, WAIT_CLEAR };
Sequence sequence = IDLE;
unsigned long sequenceStarted = 0;
unsigned long lastCounted = 0;
unsigned long lastSample = 0;
bool aActive = false;
bool bActive = false;

float distanceCm(uint8_t trig, uint8_t echo) {
  digitalWrite(trig, LOW);
  delayMicroseconds(2);
  digitalWrite(trig, HIGH);
  delayMicroseconds(10);
  digitalWrite(trig, LOW);
  unsigned long duration = pulseIn(echo, HIGH, 25000UL);
  if (duration == 0) return 999.0;
  return duration * 0.0343 / 2.0;
}

bool nearSensor(float distance, bool wasActive) {
  return wasActive ? distance < RELEASE_CM : distance < NEAR_CM;
}

void emitCount(bool entering) {
  Serial.println(entering
    ? F("{\"arrivals\":1,\"departures\":0}")
    : F("{\"arrivals\":0,\"departures\":1}"));
  lastCounted = millis();
  sequence = WAIT_CLEAR;
}

void setup() {
  pinMode(A_TRIG, OUTPUT);
  pinMode(A_ECHO, INPUT);
  pinMode(B_TRIG, OUTPUT);
  pinMode(B_ECHO, INPUT);
  Serial.begin(115200);
}

void loop() {
  unsigned long now = millis();
  if (now - lastSample < SAMPLE_INTERVAL_MS) return;
  lastSample = now;

  // Trigger separately so the two ultrasonic echoes do not overlap.
  float aDistance = distanceCm(A_TRIG, A_ECHO);
  delay(25);
  float bDistance = distanceCm(B_TRIG, B_ECHO);
  bool nextA = nearSensor(aDistance, aActive);
  bool nextB = nearSensor(bDistance, bActive);
  bool aRising = nextA && !aActive;
  bool bRising = nextB && !bActive;
  aActive = nextA;
  bActive = nextB;

  if (sequence == WAIT_CLEAR) {
    if (!aActive && !bActive) sequence = IDLE;
    return;
  }
  if (sequence != IDLE && now - sequenceStarted > SEQUENCE_TIMEOUT_MS) {
    sequence = IDLE;
  }
  if (now - lastCounted < DEBOUNCE_MS) return;

  if (sequence == IDLE) {
    if (aRising && !bRising) { sequence = A_FIRST; sequenceStarted = now; }
    else if (bRising && !aRising) { sequence = B_FIRST; sequenceStarted = now; }
  } else if (sequence == A_FIRST && bRising) {
    emitCount(true);
  } else if (sequence == B_FIRST && aRising) {
    emitCount(false);
  }
}
