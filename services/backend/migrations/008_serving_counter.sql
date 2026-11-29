-- The cafeteria has one serving counter, where usually two people serve soup, rice, the main
-- dish, and sides, and one register. Profiles saved with three separate stations become the
-- counter (with the soup and main dish times as its steps) and the register; the counter's
-- usual staff is the sum of the two former stations. Shift plans saved for those stations are
-- dropped: they cannot be merged into counter rows reliably, and none existed outside
-- development before this layout.
UPDATE settings
SET value = json_set(value, '$.stations', json_array(
  json_object(
    'id', 'serving', 'name', 'Serving counter',
    'staff', json_extract(value, '$.stations[0].staff') + json_extract(value, '$.stations[1].staff'),
    'tasks', json_array(
      json_object('id', 'soup', 'name', json_extract(value, '$.stations[0].name'),
        'seconds', json_extract(value, '$.stations[0].serviceSeconds'),
        'sdSeconds', json_extract(value, '$.stations[0].serviceSdSeconds')),
      json_object('id', 'main', 'name', json_extract(value, '$.stations[1].name'),
        'seconds', json_extract(value, '$.stations[1].serviceSeconds'),
        'sdSeconds', json_extract(value, '$.stations[1].serviceSdSeconds')))),
  json_object(
    'id', 'payment', 'name', json_extract(value, '$.stations[2].name'),
    'staff', json_extract(value, '$.stations[2].staff'),
    'tasks', json_array(
      json_object('id', 'payment', 'name', json_extract(value, '$.stations[2].name'),
        'seconds', json_extract(value, '$.stations[2].serviceSeconds'),
        'sdSeconds', json_extract(value, '$.stations[2].serviceSdSeconds'))))))
WHERE key = 'cafeteria' AND json_extract(value, '$.stations[0].id') = 'soup';

DELETE FROM shift_plans
WHERE EXISTS (SELECT 1 FROM json_each(shift_plans.plan) WHERE json_extract(value, '$.station') IN ('soup', 'main'));
