-- Student tickets and their Web Push subscriptions are retired: waits are now measured from
-- register payments (005_payments.sql). Their indexes are dropped with the tables.
DROP TABLE IF EXISTS push_subscriptions;
DROP TABLE IF EXISTS tickets;
