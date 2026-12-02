# Job Radar VN — live API demo snapshot

Captured: **2026-11-29 21:58 UTC**
Configuration: [seven public employer boards](../config/boards.demo.json).

This is a point-in-time ATS snapshot, not a live feed or a promise that a role is still open. Posting dates are source-provided and unverified. Fit scores were calculated with `config/profile.example.json`; they are deterministic guidance, not a hiring prediction. Job descriptions and compensation text are intentionally omitted. Additional address-first, employer-site, job-board, and public social/search leads are recorded separately in [regional-discovery.md](../docs/regional-discovery.md); they are not in this automated scan yet.

## Board health

| Board | Result |
| --- | ---: |
| Axon / Greenhouse | 458 postings |
| GeoComply / Lever | 13 postings |
| Gradion / Lever | 6 postings |
| Keyloop / Lever | 52 postings |
| NAVER Vietnam / Greenhouse | 0 postings; successful response |
| Dedale Intelligence / Ashby | 29 postings |
| BJAK / Ashby | Error: response exceeded the 8,000,000-byte cap |

Six boards succeeded with **558 postings** in total. BJAK's failure is surfaced as a source error; it is not treated as an empty result. Several configured boards are global and return many non-Vietnam roles, so location and work-eligibility must be checked before applying.

## Vietnam postings worth checking

Six GeoComply internships appeared in the latest API response:

| Fit | Role | Location | Posted (source-provided) | Apply |
| ---: | --- | --- | --- | --- |
| 78/100 | QA Intern (Anti-Spoofing Testing) | Ho Chi Minh, Vietnam | 2026-11-20 | [Apply](https://jobs.lever.co/geocomply-2/1f8eab30-b4c4-4db1-8d8e-df35a928ab6f/apply) |
| 73/100 | Software Engineer Intern (Infrastructure & Platform) | Ho Chi Minh, Vietnam | 2026-11-20 | [Apply](https://jobs.lever.co/geocomply-2/4e25633d-46b5-4d0b-982a-49d75de27e3d/apply) |
| 71/100 | Data Analyst Intern | Ho Chi Minh, Vietnam | 2026-11-25 | [Apply](https://jobs.lever.co/geocomply-2/11ad6237-db76-46e5-8ee9-43db2855fa22/apply) |
| 64/100 | Android Security Engineer Intern | Ho Chi Minh, Vietnam | 2026-11-23 | [Apply](https://jobs.lever.co/geocomply-2/247051e6-340d-475e-bf45-a710f339dcf4/apply) |
| 64/100 | Machine Learning Engineer Intern | Ho Chi Minh, Vietnam | 2026-11-23 | [Apply](https://jobs.lever.co/geocomply-2/18d27a96-37c0-4905-b84a-72c24aa48458/apply) |
| 61/100 | iOS Engineer Intern | Ho Chi Minh, Vietnam | 2026-11-20 | [Apply](https://jobs.lever.co/geocomply-2/1b81c7c7-6cb1-458c-8f58-06b5f3cc7f46/apply) |

Other Vietnam-based leads in the response:

| Role | Company | Note | Apply |
| --- | --- | --- | --- |
| Junior Snowflake & Power BI Developer | Keyloop | HCMC; role and level are explicit in the title. | [Apply](https://jobs.lever.co/keyloop/bdd65496-17e8-4304-895f-cda71f06e8a8/apply) |
| Android Engineer I | Axon | HCMC; “I” is in the title, but experience requirements still need direct review. | [Apply](https://job-boards.greenhouse.io/axon/jobs/7997833003) |
| Firmware Engineer I | Axon | HCMC; level is not independently confirmed from the listing title alone. | [Apply](https://job-boards.greenhouse.io/axon/jobs/7992162003) |
| Embedded Software Engineer I | Axon | HCMC; level is not independently confirmed from the listing title alone. | [Apply](https://job-boards.greenhouse.io/axon/jobs/7852733003) |

The source API returning a posting does not prove that the employer still accepts applications. Recheck the direct page, requirements, and location eligibility. Jobs from company sites and address clusters are researched separately in [regional-discovery.md](../docs/regional-discovery.md).
