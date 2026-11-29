-- Every customer gets one soup, one side dish (rice or pasta), and one main dish. The serving
-- counter's combined "soup and rice" step becomes two items with the times measured on 27 Nov
-- 2026: soup 6.10 s (standard deviation 1.42) and side dish 8.72 s (2.28). The wait model still
-- adds them up, because the same person serves both.
UPDATE settings
SET value = json_set(value, '$.stations[0].tasks', json_array(
  json_object('id', 'soup', 'name', 'Soup', 'seconds', 6.1, 'sdSeconds', 1.42),
  json_object('id', 'side', 'name', 'Side dish (rice or pasta)', 'seconds', 8.72, 'sdSeconds', 2.28),
  json(json_extract(value, '$.stations[0].tasks[1]'))))
WHERE key = 'cafeteria' AND json_array_length(value, '$.stations[0].tasks') = 2;
