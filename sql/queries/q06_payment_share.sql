-- Q-06 Share of completed payments by method type.
-- The window total is the completed payment count, so the percentages sum to 100.
-- Expected on the sample seed: credit_card 13 / 65.00, debit_card 5 / 25.00,
-- wallet 2 / 10.00.
-- Owner: Mert Arda Duran. Push this file to ABROAD on 2 Dec 2026.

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
