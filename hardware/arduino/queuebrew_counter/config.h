// QueueBrew counter settings. Adjust these values during physical calibration;
// they are compile-time defaults and are not verified on hardware by code review.
#pragma once

#include <stdint.h>

// Both sensors are on the same side of the doorway and point straight across it
// at the opposite side, with parallel beams. Sensor A is in front (outer side)
// and sensor B is directly behind it along the entering direction, at the same
// height, not diagonally across the doorway. Direction comes from which beam is
// blocked and cleared first; a spacing of 20 to 25 cm keeps that order clear of
// arm swing, while under about 10 cm it becomes unreliable.
// Mount both at about waist height. Both sensors use 5V and GND.
// Pins match the cafeteria door installation (checked with a pin scan on 2026-11-30).
const uint8_t A_TRIG = 2;
const uint8_t A_ECHO = 4;
const uint8_t B_TRIG = 3;
const uint8_t B_ECHO = 5;

const unsigned long SERIAL_BAUD = 115200;

// The sensors are pinged one at a time, alternating A and B, one ping every
// PING_INTERVAL_MS, so each sensor is read every 2 * PING_INTERVAL_MS (50 ms).
// With both sensors on one side, a ping that crosses the doorway twice returns
// to that side after about 20 ms (1.7 m doorway) and would look like a person
// to the other sensor if it were already listening. 25 ms waits that echo out;
// use a longer gap for a wider doorway. Not yet tested on the installed sensors.
const unsigned long PING_INTERVAL_MS = 25;

// Echo timeout; 25000 us is about 4.3 m and must cover the empty doorway width
// (about 58 us per cm). A timeout reads as "no echo".
const unsigned long ECHO_TIMEOUT_US = 25000UL;

// After power-up or a USB reconnect (which resets the board), each sensor takes
// this many readings of the empty doorway (about 2 s) and uses their upper
// quartile as its baseline. Keep the doorway clear for a moment after a reset.
const uint8_t CALIBRATION_READINGS = 40;

// A sensor's beam counts as blocked when a reading differs from its baseline by
// more than DETECT_CHANGE_CM (shorter, longer, or no echo), and as clear again
// when readings return within RELEASE_CHANGE_CM of the baseline (hysteresis).
const float DETECT_CHANGE_CM = 30.0;
const float RELEASE_CHANGE_CM = 15.0;

// A sensor changes state only after this many consecutive readings agree, which
// filters single bad readings. The change is timestamped at the first of them.
// Three readings take 150 ms; a person blocks a beam for 200 ms or more.
const uint8_t CONFIRM_READINGS = 3;

// If a beam stays blocked by something that does not move (readings within
// STABLE_TOLERANCE_CM) for RECALIBRATE_AFTER_MS, that reading becomes the new
// baseline and the passage in progress is dropped without a count. This
// recovers from an object left in the doorway. A steady reading longer than the
// baseline, blocked or not, means someone stood in the doorway during
// calibration (the empty doorway is the longest distance), so it is adopted
// after WIDER_BASELINE_AFTER_MS.
const float STABLE_TOLERANCE_CM = 3.0;
const unsigned long RECALIBRATE_AFTER_MS = 10000;
const unsigned long WIDER_BASELINE_AFTER_MS = 2000;

// Set to true to print baselines, beam changes, and passage decisions as plain
// text for calibration in the Serial Monitor. The bridge ignores these lines,
// so keep it false for normal use.
const bool DEBUG_EVENTS = false;
