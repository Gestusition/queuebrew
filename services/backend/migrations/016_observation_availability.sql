ALTER TABLE observations ADD COLUMN captured_at TEXT;
ALTER TABLE observations ADD COLUMN available_at TEXT;
ALTER TABLE observations ADD COLUMN simulation_epoch INTEGER CHECK (simulation_epoch >= 0);
CREATE INDEX observations_replay_epoch_idx ON observations(source, simulation_epoch, recorded_at);
