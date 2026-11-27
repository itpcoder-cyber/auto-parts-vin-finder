# Changelog

## v1.0.0
- Initial ISLI AI v2.0 Universal Skill Runtime (USR) release for `auto-parts-vin-finder`.
- Added single-call `find_parts_by_vin` endpoint with parallel fan-out across NHTSA vPIC, CatCar.info, MegaZip, Spareto, FCP Euro, and RockAuto.
- Added `search_by_part_number` for aftermarket cross-referencing and `get_catalog_group_parts` for CatCar OEM assembly extraction.
- Added canonical automotive categorization (`engine`, `braking`, `suspension_steering`, `filters_maintenance`, `electrical_lighting`, `transmission_clutch`, `body_interior`, `exhaust_emission`, `other`).
