# Regional company and hiring-source discovery

Checked **2026-11-30**. This is a point-in-time research log, not a complete census or a guarantee that a vacancy is still open. The discovery loop is additive:

1. Find a technology cluster or office building from a public directory.
2. Verify each tenant's name and address from a company or directory source.
3. Follow the company to its official careers page, public ATS board, or recruitment post.
4. Use job boards and publicly indexed Facebook/LinkedIn/YouTube/Google results to find leads, then verify them at the employer/source page.
5. Keep `active`, `expired`, `level unknown`, and `not verified` distinct. Do not mark a job closed merely because a post disappears from a search result.

The CLI currently ingests Greenhouse, Lever, and Ashby boards only. The sources below are researched leads; they are not yet automatically added to SQLite or the daily digest.

## Ho Chi Minh City: Quận 7 — Tân Thuận and Phú Mỹ Hưng

Treat this as two nearby subclusters, not one building:

| Subcluster/company | Address evidence | Official hiring/source lead | Current evidence |
| --- | --- | --- | --- |
| Tân Thuận Export Processing Zone (EPZ) | [Tan Thuan EPZ](https://tanthuan.com.vn/tan-thuan-driving-toward-high-tech-and-innovation) reports 250+ operating companies and names technology companies including VNG and FPT. Its [partners/clients page](https://tanthuan.com.vn/partners-clients) is a discovery index, not proof every named client is an office tenant. | Use the zone's company pages and links to resolve employers individually. | Good cluster seed; not a complete tech-company tenant list. |
| VNG / VNG Campus | [VNG's office page](https://vng.com.vn/contactus.html?lang=vi) gives its headquarters as Lot Z06, Street 13, Tan Thuan Ward, HCMC. | [VNG Careers](https://career.vng.com.vn/co-hoi-nghe-nghiep); [VNGGames NextGen 2026](https://career.vng.com.vn/danh-cho-sinh-vien/vnggames-next-gen) | The early-career NextGen page had a **2026-03-30** deadline and is expired. A separately indexed VNGGames Software Engineer role required 4+ years; a project-management intern result targeted Chinese-language majors, not IT engineering. No current entry-level engineering post was confirmed. |
| Zalo | Zalo's 2026 program page says its entry test and interview were offline at VNG Campus. Zalo is a VNG product, so this is a related employer channel, not a separate confirmed building tenant. | [Zalo Tech Fresher 2026](https://zalo.careers/techfresher) | Registration was **May 4–22, 2026**; the program is closed. Keep as a recurring annual source, not a current opening. |
| FPT IS | [FPT IS contact page](https://fpt-is.com/lien-he/) lists Lot B3, Sang Tao Street, E-Office Zone, Tan Thuan EPZ. | [FPT IS](https://fpt-is.com/) | Address verified; no current intern/junior vacancy was confirmed in this pass. Do not conflate FPT IS with FPT Software. |
| FPT Telecom | [FPT Jobs](https://fptjobs.vn/tuyen-dung) is its official hiring portal and links to official Facebook, LinkedIn, and TikTok recruitment channels. | [SVCNTS 2026](https://fptjobs.vn/SVCNTS2026) targets third/final-year students in IT, electronics/telecom and related tracks, with HCMC as a work location. | Relevant program lead, but its page gives no closing date; verify that its form still accepts applications. A separate FPT Telecom internship notice closed **2026-05-20** and is expired. Some ordinary indexed vacancies also had July 2026 deadlines, now past. |
| CMC / CMC TS | [CMC contact page](https://www.cmc.com.vn/contact-en) lists its HCMC branch in Tan Thuan EPZ; [CMC Creative Space](https://www.cmc.com.vn/insight-detail/cmc-creative-space-the-headquarters-of-cmc-in-ho-chi-minh-city-officially-formed-201807251937.html) describes its Quận 7 office/data-center site. | [CMC TS careers filtered to Quận 7](https://careers.cmcts.com.vn/jobs?location=491); [Talent Trainee/IT filter](https://careers.cmcts.com.vn/jobs?location=&type=it&dept=&return=1) | The Quận 7 page showed Project Manager (IT Solutions) and other non-entry roles. The separate Talent Trainee/IT filter returned no listed roles at capture. |
| Ampere Computing | The [Tan Thuan cluster article](https://tanthuan.com.vn/tan-thuan-driving-toward-high-tech-and-innovation) names Ampere among technology companies; verify the exact local office before attributing an individual job to the EPZ. | [Ampere Vietnam careers](https://careers.amperecomputing.com/search/jobs/in/country/vietnam) | Search results showed HCMC engineering roles (verification, firmware, and software). The pages did not establish intern/junior level; treat as leads and inspect requirements. |
| MoMo / M_Service | MoMo's [official contact page](https://www.momo.vn/hoi-dap/thong-tin-lien-he) gives its HCMC headquarters as Floor 6, Phu My Hung Building, 8 Hoang Van Thai, Tan My Ward, HCMC. This is the Phu My Hung subcluster, not the Tân Thuận EPZ. | [MoMo current openings](https://momo.careers/jobs-opening); [Trainee - Operations Engineering](https://momo.careers/jobs/trainee-operation-engineering-20494); [Trainee - SDET](https://momo.careers/jobs/trainee-software-development-engineers-in-test-sdets-20526) | The two trainee detail pages were accessible in November 2026 and explicitly accept final-year students/fresh graduates with under 2 years' experience; both are HCMC, six-month programs. No closing date was shown, so verify the live application control. The general openings page also lists senior roles, which are not junior matches. |

This confirms the user's Q7 lead while keeping company/brand identity and geography precise: VNG/Zalo and FPT IS are tied to Tân Thuận; MoMo is nearby in Phú Mỹ Hưng. FPT Telecom, FPT IS, FPT Software, and the FPT parent must remain separate employer records unless a specific office/job source joins them.

## Ho Chi Minh City: Quang Trung Software City (QTSC)

QTSC is a strong address-first pilot because its [enterprise directory](https://www.qtsc.com.vn/doanh-nghiep) lists member companies and buildings, and [QTSC reported 114 digital-technology companies](https://www.qtsc.com.vn/tin-tuc/lanh-dao-ubnd-tphcm-lam-viec-voi-qtsc-ve-dinh-huong-phat-trien-trong-giai-doan-moi) in 2026. Its [recruitment feed](https://www.qtsc.com.vn/tin-tuyen-dung) is a second, separate source for member-company announcements.

| Company / post | Source and date | Assessment for intern/fresher/junior |
| --- | --- | --- |
| TMA Internship Batch 54 | [QTSC recruitment notice](https://www.qtsc.com.vn/tin-tuc/tma-tuyen-thuc-tap-sinh-khoa-54), 2026-10-30; [TMA internship page](https://www.tma.vn/tuyen-dung/thuc-tap) confirms the ongoing program and HCMC location option. The notice lists AI Engineer, Full Stack Developer, BA, UX/UI and other tracks, with applications through 2026-12-25. | **Relevant and within the stated deadline at capture.** Confirm the exact track and application status on the employer page before applying. |
| TMA AI Engineer | [QTSC notice](https://www.qtsc.com.vn/tin-tuc/tma-tuyen-dung-vi-tri-ai-engineer), 2026-11-12 | Requires 5+ years in ML/Data Science and 2+ years with LLM/GenAI; exclude from entry-level matches. |
| Rakus Java/PHP | [QTSC notice](https://www.qtsc.com.vn/tin-tuc/rakus-tuyen-dung-vi-tri-php-va-java-11-2026), 2026-11-04 | Senior/Principal roles ask for 4–5+ years; exclude from entry-level matches. |
| DigiEx Group Fullstack Engineer | [QTSC notice](https://www.qtsc.com.vn/tin-tuc/digiex-group-tuyen-dung-fullstack-engineer), 2026-11-06 | Level and deadline are not stated in the notice; keep as `level unknown`, not a confirmed junior opening. |
| DIGI-TEXX Software Engineer Intern | [CareerViet result](https://vieclamit.careerviet.vn/tim-viec-lam/software-engineer-intern.35C8D127.html) places the job at Anna Building, QTSC. Indexed variants showed conflicting closing dates around 2026-11-29/2026-12-05. | Discovery lead only; date conflict means it must not be reported as currently open without confirmation from DIGI-TEXX. |

## Other HCMC discovery channels

- [VINASA's HCMC member directory](https://vinasa.org.vn/Default.aspx?sname=vinasa&sid=4&pageid=3074&catid=4282&catname=hoi-vien-ho-chi-minh) provides company names and addresses across districts. Use it to seed building/area clusters (including Districts 1–5); membership is not proof of a current vacancy or complete office occupancy.
- TechJobs, TopDev, CareerViet, and university job portals are useful employer/job discovery indexes. Their listings are leads; direct employer pages take precedence for status and requirements.
- Public search surfaced a LinkedIn-indexed EON TECH Software Engineering Internship in HCMC, but no employer-owned application source or closing date was confirmed in this pass. Keep it as an unverified lead, not an active match.
- Facebook results for TMA internship were dated 2024; they are stale. TMA's [YouTube channel](https://www.youtube.com/@Tmasolutions/videos) is an employer discovery channel, but no current opening was verified from the videos checked.
- Google-indexed public pages can broaden discovery. Do not automate access to login/CAPTCHA/challenge-protected content, scrape gated LinkedIn/Facebook pages, or work around a 403/robots restriction. Verify a social/search lead through an accessible employer career page or official public post.

VNGGames' [NextGen 2026 page](https://career.vng.com.vn/danh-cho-sinh-vien/vnggames-next-gen) advertised Software Engineer and Game Developer tracks for early-career candidates, but its application deadline was **2026-03-30**; it is expired. Zalo Tech Fresher also closed in May. These are valuable recurring employer channels, not current openings.

## Next expansion order

1. Expand the Tân Thuận EPZ and QTSC company lists from their public directories; resolve every company's official website and careers/social links.
2. Build the District 1–5 building/company map from VINASA plus official building/tenant sources; don't infer tenants from a neighborhood name.
3. Add Thu Duc/Saigon Hi-Tech Park and nearby Bình Dương/Đồng Nai clusters after locating current, authoritative tenant directories.
4. Integrate sources individually: documented ATS/feed/API first, then bounded site-specific public pages where permitted. Keep source provenance, fetch errors, deadline evidence, and unknown level visible in the digest.
