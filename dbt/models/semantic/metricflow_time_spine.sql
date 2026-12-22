-- One row per day, the calendar MetricFlow joins to for time grains and cumulative windows.
-- Covers the Olist range (2016-09 to 2018-10) with margin.
select cast(d as date) as date_day
from unnest(sequence(date '2016-01-01', date '2019-12-31', interval '1' day)) as t(d)
