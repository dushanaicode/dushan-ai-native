-- 仅用于隔离模拟环境，初始化后、首次启动前执行。
-- Run only in isolated mock environments after seeding and before first startup.
UPDATE system_menu
SET status = 1
WHERE id = 10000000500604 AND permission = 'pay:demo-order:mock-pay' AND status = 0;

UPDATE system_menu
SET status = 1
WHERE id = 10000000500305 AND permission = 'pay:order:mock-pay' AND status = 0;
