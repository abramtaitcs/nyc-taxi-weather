-- Quarantine: every bronze trip row that did not make it into silver, with the reason.
-- Rejected rows are kept, not deleted, so each rule can be audited and its threshold revisited.

select *
from {{ ref('int_yellow_trips_classified') }}
where reject_reason is not null
