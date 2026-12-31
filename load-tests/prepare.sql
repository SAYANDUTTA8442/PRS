-- Disposable databases only: adds 500 SL berths to every seeded run.
INSERT INTO run_coaches (run_id, coach_number, class_code)
SELECT run_id, 'LOAD', 'SL' FROM train_runs ON CONFLICT DO NOTHING;
INSERT INTO run_berths (run_coach_id, berth_number, berth_type)
SELECT run_coach_id, n, 'LB' FROM run_coaches, generate_series(1, 500) n
WHERE coach_number = 'LOAD' ON CONFLICT DO NOTHING;
