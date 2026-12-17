-- No vendor may lose more than 10% of its rows to the reject rules.
-- A rule that removes most of one vendor's feed is describing how that vendor records trips,
-- not finding bad trips. This is how vendor 7 was found: it sets dropoff equal to pickup on every
-- trip, and the first version of the duration rule rejected all of them. On the real
-- Dec 2025 to Feb 2026 data the highest share is 1.3% (vendor 2, mostly reversal rows).

select
    vendor_id,
    count(*) as bronze_rows,
    count(reject_reason) as rejected_rows
from {{ ref('int_yellow_trips_classified') }}
group by vendor_id
having count(reject_reason) > 0.10 * count(*)
