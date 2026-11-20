// QueueBrew counter settings. Adjust these values during physical calibration;
// they are compile-time defaults and are not verified on hardware by code review.
#pragma once

// Sensor A is before sensor B along the entering direction. Both sensors use 5V and GND.
const uint8_t A_TRIG = 2;
const uint8_t A_ECHO = 3;
const uint8_t B_TRIG = 4;
const uint8_t B_ECHO = 5;

const unsigned long SERIAL_BAUD = 115200;
// A crossing must reach the second sensor within this window.
const unsigned long SEQUENCE_TIMEOUT_MS = 1500;
// Minimum gap between two counted crossings.
const unsigned long DEBOUNCE_MS = 500;
// Time between sensor sample pairs.
const unsigned long SAMPLE_INTERVAL_MS = 70;
// Pause between triggering sensor A and sensor B so echoes do not overlap.
const unsigned long INTER_SENSOR_DELAY_MS = 25;
// Echo timeout; about 4 m of range.
const unsigned long ECHO_TIMEOUT_US = 25000UL;
// A person is detected below NEAR_CM and released above RELEASE_CM (hysteresis).
const float NEAR_CM = 60.0;
const float RELEASE_CM = 75.0;
