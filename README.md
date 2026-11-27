# Multi-Source VIN Auto Parts Finder (`auto-parts-vin-finder`)

An **ISLI AI v2.0 Universal Skill Runtime (USR)** microservice that lets AI agents search for vehicle parts by **VIN** or **part number** across multiple accessible OEM and aftermarket catalogs in parallel, returning clean, categorized JSON.

## Sources

- **NHTSA vPIC + Morocco/EU VDS** (`vpic.nhtsa.dot.gov/api/`) — Free VIN decoding (Make, Model, Year, Engine, Fuel, Body, Trim) + Morocco/EU WMI/VDS routing (Dacia `UU1`, Renault `VF1`, Peugeot `VF3`, Citroën `VF7`, Fiat `ZFA`)
- **CatCar.info** (`catcar.info`) — OEM & aftermarket catalogs across 25+ brands with automatic model & group tree navigation
- **AutoZone.ma** (`autozone.ma`) — Moroccan auto parts store (`MAD` pricing)
- **MegaZip** (`megazip.net`) — OEM catalog & pricing by VIN or part number
- **FCP Euro** (`fcpeuro.com`) — European OEM & aftermarket parts
- **RockAuto** (`rockauto.com`) — Aftermarket catalog categories by Year/Make/Model

## Endpoints

| Endpoint | Method | Purpose |
|---|---|---|
| `/health` | `GET` | Health probe (`{"status": "ok"}`) |
| `/.well-known/isli-manifest` | `GET` | Skill manifest JSON |
| `/find-parts-by-vin` | `POST` | Single-call VIN decode + multi-source categorized parts search |
| `/search-by-part-number` | `POST` | Cross-reference an OEM/aftermarket part number across stores |
| `/get-catalog-group-parts` | `POST` | Extract OEM part numbers & diagrams from a CatCar.info group URL |

All `POST` endpoints require `X-Internal-Auth` (`HS256` JWT signed with `JWT_SECRET`).

## Local Development & Testing

```bash
pip install -r requirements-dev.txt
pytest -v
```

### Docker Smoke Test

```bash
docker build -t auto-parts-vin-finder .
docker run -d --name vin-finder -p 8000:8000 -e JWT_SECRET=dev-secret auto-parts-vin-finder
curl -s http://localhost:8000/health
```

## ISLI Registry Entry (`index.json`)

```json
{
  "id": "auto-parts-vin-finder",
  "name": "Multi-Source VIN Auto Parts Finder",
  "description": "Searches multiple accessible OEM and aftermarket auto parts sources by VIN and returns categorized vehicle specs, part groups, and OEM/aftermarket references.",
  "author": "ISLI Community",
  "git_url": "https://github.com/<your-username>/oscaro-vin-scrapper",
  "tags": ["automotive", "vin", "parts", "scraper", "web"],
  "version": "v1.0.0"
}
```
