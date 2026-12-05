# Sample knowledge base: sources and licences

Every file below is labelled **sample** (demo content). Files marked **real** are adapted from public-domain US government pages (wording lightly adapted, e.g. 112 for India; not endorsed by the agency). The rest are own work written for NeuroRoute (`sample: true` in front matter, D12/D26). Products, the BrightPath company and its program are fictional. Own-work health pages give general points from public guidance as **reference only; no WHO or Red Cross text was copied**.

| App | File | Source | Licence |
|---|---|---|---|
| venturexr_tutor | phonics-lesson-1.md | own sample (fictional VentureXR lesson) | CC BY 4.0 |
| venturexr_tutor | phonics-lesson-2.md | own sample (fictional VentureXR lesson) | CC BY 4.0 |
| venturexr_tutor | numeracy-counting.md | own sample (fictional VentureXR lesson) | CC BY 4.0 |
| ar_assistant | device-guide.md | own sample (fictional headset) | CC BY 4.0 |
| ar_assistant | first-aid-basics.md | own sample; reference: WHO / Red Cross basic first-aid guidance | CC BY 4.0 |
| ar_assistant | medicine-safety.md | own sample; reference: WHO "Medication Without Harm" | CC BY 4.0 |
| ar_assistant | cdc-heat-illness.md | **real**: CDC NIOSH "Heat-related Illnesses", https://www.cdc.gov/niosh/heat-stress/about/illnesses.html (adapted) | Public domain (US federal work, 17 U.S.C. 105) |
| ar_assistant | fda-medicine-disposal.md | **real**: FDA "Where and How to Dispose of Unused Medicines", https://www.fda.gov/consumers/consumer-updates/where-and-how-dispose-unused-medicines (adapted) | Public domain (US federal work, 17 U.S.C. 105) |
| support_bot | training-program-faq.md | own sample (fictional BrightPath program) | CC BY 4.0 |
| support_bot | account-help.md | own sample (fictional BrightPath program) | CC BY 4.0 |

Load all three apps (from `backend/`): `uv run python -m neuroroute.rag.ingest --all`
