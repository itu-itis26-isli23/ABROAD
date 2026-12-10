-- Q-02 Station utilization over the last @days days.
-- Used minutes come from sessions. Available minutes are operational points
-- times the station's daily open minutes times @days.
-- Owner: Muhammed Emin Adıyaman.
-- The sample sessions from 23 Nov onward stay inside the 30-day window through 22 Dec 2026.
-- @operator_id NULL lists every operator. The Flask report sets both variables from its form.

SET time_zone = '+03:00';
SET @days = 30;
SET @operator_id = NULL;

SELECT s.station_id,
       s.name,
       COALESCE(used.used_minutes, 0) AS used_minutes,
       avail.available_minutes,
       ROUND(
         100 * COALESCE(used.used_minutes, 0) / NULLIF(avail.available_minutes, 0),
         2
       ) AS utilization_pct
FROM ChargingStation AS s
JOIN (
  SELECT station_id,
         open_time,
         close_time,
         COUNT(*) * @days * (TIME_TO_SEC(TIMEDIFF(close_time, open_time)) / 60) AS available_minutes
  FROM (
    SELECT cs.station_id, cs.open_time, cs.close_time
    FROM ChargingStation AS cs
    JOIN ChargingPoint AS cp ON cp.station_id = cs.station_id AND cp.status = 'operational'
    WHERE cs.status = 'active'
  ) AS open_points
  GROUP BY station_id, open_time, close_time
) AS avail ON avail.station_id = s.station_id
LEFT JOIN (
  SELECT cp.station_id,
         SUM(TIMESTAMPDIFF(MINUTE, ses.start_time, ses.end_time)) AS used_minutes
  FROM ChargingSession AS ses
  JOIN Reservation AS r ON r.reservation_id = ses.reservation_id
  JOIN ChargingPoint AS cp ON cp.point_id = r.point_id
  WHERE ses.end_time IS NOT NULL
    AND ses.start_time >= NOW() - INTERVAL @days DAY
  GROUP BY cp.station_id
) AS used ON used.station_id = s.station_id
WHERE s.status = 'active'
  AND (@operator_id IS NULL OR s.operator_id = @operator_id)
ORDER BY utilization_pct DESC, s.name;
