// QueueBrew directional counter for Arduino Nano and two HC-SR04 sensors that
// face each other across the doorway. Pins, timing, and thresholds live in config.h.
//
// Each sensor learns the empty-doorway distance at startup and treats a clear
// change from it as a blocked beam, so the whole doorway width is covered.
// A passage starts when either beam is blocked and ends when both are clear
// again. It counts as an arrival when A was blocked before B and cleared before
// B, and as a departure for the reverse. A passage that blocked only one beam,
// or whose blocked and cleared orders disagree (someone stepped in and backed
// out), is not counted. People who never leave both beams clear between them
// merge into one passage.

#include "config.h"

const uint8_t SENSOR_A = 0;
const uint8_t SENSOR_B = 1;
const char SENSOR_NAMES[2] = {'A', 'B'};

struct Sensor {
  uint8_t trig;
  uint8_t echo;
  float baseline;             // empty-doorway distance
  uint8_t samples;            // calibration readings taken so far
  float calibration[CALIBRATION_READINGS];
  bool active;                // filtered state: beam blocked
  uint8_t streak;             // consecutive readings that disagree with `active`
  unsigned long streakStarted;
  float stableValue;          // for recalibration while blocked
  unsigned long stableSince;
  unsigned long lastGoodEcho;
};

Sensor sensors[2];

bool inPassage = false;
bool seenOn[2];
bool seenOff[2];
unsigned long onAt[2];
unsigned long offAt[2];

uint8_t nextSensor = SENSOR_A;
unsigned long lastPing = 0;
unsigned long lastHeartbeat = 0;
bool lastHeartbeatHealthy = false;

float distanceCm(const Sensor &sensor) {
  digitalWrite(sensor.trig, LOW);
  delayMicroseconds(2);
  digitalWrite(sensor.trig, HIGH);
  delayMicroseconds(10);
  digitalWrite(sensor.trig, LOW);
  unsigned long duration = pulseIn(sensor.echo, HIGH, ECHO_TIMEOUT_US);
  if (duration == 0) return 999.0;
  return duration * 0.0343 / 2.0;
}

// Sorts `values` in place and returns the element at `position`.
float sortedValue(float *values, uint8_t count, uint8_t position) {
  for (uint8_t i = 1; i < count; i++) {
    float value = values[i];
    int8_t j = i - 1;
    while (j >= 0 && values[j] > value) {
      values[j + 1] = values[j];
      j--;
    }
    values[j + 1] = value;
  }
  return values[position];
}

// True when `first` happened before `second`; safe across millis() overflow.
bool before(unsigned long first, unsigned long second) {
  return (long)(first - second) < 0;
}

void debugBaseline(uint8_t index, const __FlashStringHelper *label) {
  if (!DEBUG_EVENTS) return;
  Serial.print(SENSOR_NAMES[index]);
  Serial.print(label);
  Serial.println(sensors[index].baseline);
}

void emitCount(bool entering) {
  Serial.println(entering
    ? F("{\"arrivals\":1,\"departures\":0}")
    : F("{\"arrivals\":0,\"departures\":1}"));
}

void finishPassage() {
  inPassage = false;
  bool complete = seenOn[SENSOR_A] && seenOn[SENSOR_B] && seenOff[SENSOR_A] && seenOff[SENSOR_B];
  bool aOnFirst = before(onAt[SENSOR_A], onAt[SENSOR_B]);
  bool bOnFirst = before(onAt[SENSOR_B], onAt[SENSOR_A]);
  bool aOffFirst = before(offAt[SENSOR_A], offAt[SENSOR_B]);
  bool bOffFirst = before(offAt[SENSOR_B], offAt[SENSOR_A]);
  if (complete && aOnFirst && aOffFirst) {
    emitCount(true);
  } else if (complete && bOnFirst && bOffFirst) {
    emitCount(false);
  } else if (complete) {
    // Orders disagree (beams close together or a person turning): the beam whose blocked
    // interval is centred earlier was crossed first. Twice the midpoint avoids overflow.
    long aMid = (long)(onAt[SENSOR_A] - onAt[SENSOR_B]) + (long)(offAt[SENSOR_A] - onAt[SENSOR_B]);
    long bMid = (long)(offAt[SENSOR_B] - onAt[SENSOR_B]);
    if (aMid != bMid) {
      emitCount(aMid < bMid);
    } else if (DEBUG_EVENTS) {
      Serial.println(F("passage ignored: both beams centred together"));
    }
  } else if (DEBUG_EVENTS) {
    Serial.println(complete ? F("passage ignored: blocked and cleared orders disagree")
                            : F("passage ignored: only one beam"));
  }
}

void sensorChanged(uint8_t index, bool active, unsigned long at) {
  if (DEBUG_EVENTS) {
    Serial.print(SENSOR_NAMES[index]);
    Serial.print(active ? F(" blocked ") : F(" clear "));
    Serial.println(at);
  }
  if (active) {
    if (!inPassage) {
      inPassage = true;
      for (uint8_t i = 0; i < 2; i++) {
        seenOn[i] = false;
        seenOff[i] = false;
      }
    }
    if (!seenOn[index]) {
      seenOn[index] = true;
      onAt[index] = at;
    }
    return;
  }
  if (inPassage && seenOn[index] && !seenOff[index]) {
    seenOff[index] = true;
    offAt[index] = at;
  }
  if (inPassage && !sensors[SENSOR_A].active && !sensors[SENSOR_B].active) {
    finishPassage();
  }
}

void readSensor(uint8_t index, unsigned long now) {
  Sensor &sensor = sensors[index];
  float distance = distanceCm(sensor);
  if (distance < 999.0) sensor.lastGoodEcho = now;

  if (sensor.samples < CALIBRATION_READINGS) {
    sensor.calibration[sensor.samples++] = distance;
    if (sensor.samples == CALIBRATION_READINGS) {
      // People only shorten the distance, so take the upper quartile rather than
      // the median: someone passing during calibration does not skew it.
      sensor.baseline = sortedValue(sensor.calibration, CALIBRATION_READINGS,
                                    CALIBRATION_READINGS * 3 / 4);
      sensor.stableValue = sensor.baseline;
      sensor.stableSince = now;
      debugBaseline(index, F(" baseline "));
    }
    return;
  }

  if (fabs(distance - sensor.stableValue) > STABLE_TOLERANCE_CM) {
    sensor.stableValue = distance;
    sensor.stableSince = now;
  } else {
    // A steady real echo (not a timeout) farther than the baseline is the empty
    // doorway; a steady blocked reading is something left in the doorway.
    bool wider = distance < 900.0 && distance > sensor.baseline + STABLE_TOLERANCE_CM;
    unsigned long steady = now - sensor.stableSince;
    if ((wider && steady >= WIDER_BASELINE_AFTER_MS) ||
        (sensor.active && steady >= RECALIBRATE_AFTER_MS)) {
      sensor.baseline = distance;
      sensor.streak = 0;
      if (sensor.active) {
        // Drop the passage this beam was part of without counting it.
        sensor.active = false;
        inPassage = false;
      }
      debugBaseline(index, F(" recalibrated "));
      return;
    }
  }

  float change = fabs(distance - sensor.baseline);
  bool blocked = sensor.active ? change > RELEASE_CHANGE_CM : change > DETECT_CHANGE_CM;
  if (blocked == sensor.active) {
    sensor.streak = 0;
    return;
  }
  if (sensor.streak == 0) sensor.streakStarted = now;
  if (++sensor.streak < CONFIRM_READINGS) return;
  sensor.active = blocked;
  sensor.streak = 0;
  sensorChanged(index, blocked, sensor.streakStarted);
}

void setup() {
  sensors[SENSOR_A].trig = A_TRIG;
  sensors[SENSOR_A].echo = A_ECHO;
  sensors[SENSOR_B].trig = B_TRIG;
  sensors[SENSOR_B].echo = B_ECHO;
  for (uint8_t i = 0; i < 2; i++) {
    pinMode(sensors[i].trig, OUTPUT);
    digitalWrite(sensors[i].trig, LOW);
    pinMode(sensors[i].echo, INPUT);
  }
  Serial.begin(SERIAL_BAUD);
}

void loop() {
  unsigned long now = millis();
  if (now - lastPing < PING_INTERVAL_MS) return;
  lastPing = now;
  readSensor(nextSensor, now);
  nextSensor = nextSensor == SENSOR_A ? SENSOR_B : SENSOR_A;

  bool healthy = true;
  for (uint8_t i = 0; i < 2; i++) {
    healthy = healthy && sensors[i].samples == CALIBRATION_READINGS &&
              sensors[i].baseline < 999.0 && sensors[i].lastGoodEcho != 0 &&
              now - sensors[i].lastGoodEcho < COVERAGE_ECHO_MAX_AGE_MS;
  }
  if (healthy != lastHeartbeatHealthy || now - lastHeartbeat >= COVERAGE_HEARTBEAT_MS) {
    lastHeartbeat = now;
    lastHeartbeatHealthy = healthy;
    Serial.println(healthy ? F("{\"heartbeat\":true}") : F("{\"heartbeat\":false}"));
  }
}
