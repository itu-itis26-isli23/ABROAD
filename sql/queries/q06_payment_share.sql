-- Q-06 Share of completed payments by method type.
-- The window total is the completed payment count, so the percentages sum to 100.
-- Expected on sql/seed_large: debit_card 10541 / 33.84, wallet 10520 / 33.77,
-- credit_card 10092 / 32.39.
-- Owner: Mert Arda Duran.

SET NAMES utf8mb4 COLLATE utf8mb4_turkish_ci;

SELECT pm.type,
       COUNT(*) AS txn_count,
       SUM(p.amount) AS revenue_try,
       ROUND(100 * COUNT(*) / SUM(COUNT(*)) OVER (), 2) AS share_pct
FROM Payment AS p
JOIN PaymentMethod AS pm ON pm.method_id = p.method_id
WHERE p.status = 'completed'
GROUP BY pm.type
ORDER BY txn_count DESC, pm.type;
