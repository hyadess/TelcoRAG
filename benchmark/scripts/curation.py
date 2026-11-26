"""Manual curation decisions, each checked by hand against knowledge_base/documents/*/markdowns.

EDITS maps a benchmark id to the fields to set. Special keys:
  _reason  why the change was made (goes to changelog.csv)
  _flag    text for the needs_verification column (leave out if the row is settled)

Ids: TG-<line>  = benchmark/raw/telecom-general.csv, line number in the file (header = line 1)
     RSS-<row>  = raw/unfiltered_data/RFC,Satellite&submarine - General  ques.csv, column `row`
     IBC-<row>  = raw/unfiltered_data/TelecomRAG - GenralQuestion.csv (ICT_policy/BPO/CMS), column `row`
     X-NN       = cross-document items (see LEGACY ids in build_benchmark.py)
Pages are printed page numbers unless written as "physical pN".
"""

FEE_BPO = ("BTRC Fee Circular of 07-11-2021 (item 9) later set the Call Center Registration Certificate fee at "
           "Tk 15,000 for 5 years and the renewal fee at Tk 15,000 for 5 years, plus 15% VAT (item 15).")
RFC_TTC = ("The Radio Frequency Charges notification of 28-11-2024 later set the Telemetry and Telecommand radio "
           "station charge at Tk 4,000 per kHz (standby/backup equipment 25%).")

EDITS: dict[str, dict] = {
    # ------------------------------------------------------------------ 4G_cellular
    "TG-406": dict(page="29", clause="Operator License clause 2 (Duration of License)",
                   _reason="Verifier NOT_FOUND only because the citation (17.04, p11-12) was wrong; 15-year term is on p29."),
    "TG-411": dict(page="36", clause="Operator License clause 11.01 (Quality of Service Obligation)",
                   _reason="20 Mbps downlink is in licence 11.01 on p36; old citation (4.02, p30) was wrong."),
    "TG-449": dict(page="14, 54", clause="Guideline 23.08; Operator License 57.08",
                   _reason="Verifier marked WRONG by comparing with 42.06 (30-day termination notice). 23.08/57.08 do say "
                           "90 days' notice to Commission, customers and stakeholders plus prior approval: answer kept, citation fixed."),
    "TG-450": dict(page="49", clause="Operator License clause 47 (Force Majeure)",
                   _reason="Citation drift (row carried 23.08/57.08); force majeure incl. 14-day notice is licence clause 47, p49."),
    "TG-460": dict(page="60", clause="Schedule-1, Item 45",
                   _reason="Definition is Schedule-1 item 45 on p60; old citation (23.01/57.01) belonged to another row."),
    "TG-461": dict(answer="It means the district powroshabha.", clause="Schedule-1, Item 46",
                   _reason="Text: '\"DISTRICT HEAD QUARTER\" means the district powroshabha' (item 46). Removed the unsupported gloss."),
    "TG-463": dict(page="10-11, 33", clause="Guideline 16.01-16.02; Operator License 6.01-6.02",
                   _reason="PBG (BDT 150 crore in 3 phases, encashed on rollout failure) is clause 16 / licence 6; old citation was drifted."),
    "TG-464": dict(page="13-14", clause="Clause 22 (Address for Correspondence)",
                   _reason="Address (Director (Licensing), IEB Bhaban) is clause 22, p13-14."),
    # ------------------------------------------------------------------ BWA
    "TG-466": dict(page="4", clause="Clause 1.01",
                   _reason="1.01: Commission empowered under section 36 of the Act to issue licences."),
    "TG-474": dict(answer="An applicant is disqualified if it (or any owner, director or partner) is insane; has been sentenced to "
                          "imprisonment of 2 years or more and 5 years have not elapsed since release; has been sentenced for an "
                          "offence under the Act and 5 years have not elapsed since release; is a bankrupt not discharged; has been "
                          "declared a defaulter loanee; had a licence cancelled by the Commission in the last 5 years; or is being "
                          "prosecuted for violation of the Act or licence conditions.",
                   page="5", clause="Clause 4.05",
                   _reason="Verifier: evidence is 4.05 p5; answer omitted the 5-years-since-release qualifier for offences under the Act."),
    "TG-477": dict(page="5-6", clause="Clause 4.02; Clause 7.02",
                   _reason="Verifier said the BTCL 4th licence is absent; it is in 4.02 p5 ('An additional BWA license (fourth license) "
                           "may be issued to BTCL'). Answer kept; citation fixed."),
    "TG-496": dict(answer="Within 1 year of licence issue, operators must install minimum operational full-fledged BTS radio sites: "
                          "5 in each Divisional Headquarters (including the whole district), 3 in each category-A district, 2 in each "
                          "category-B district and 1 in each category-C district.",
                   page="11", clause="Clause 20.01(A)",
                   _reason="First-year target (20.01 A) covers BTS sites only; the '20% Upazilas and 10% villages' part is not in the year-1 text."),
    "TG-497": dict(answer="By the end of the fifth year: all Upazilas and villages with connectivity to community access points; all "
                          "higher secondary, secondary and primary educational institutes; all cultural centres, museums, post offices "
                          "and archives; and all Union Parishad offices.",
                   page="12", clause="Clause 20.01(E)",
                   _reason="Text says 'higher secondary, secondary and primary educational institutes', not 'all educational institutes'; evidence on p12."),
    "TG-502": dict(page="42", clause="License clause 29 (Changes in Management Structure)",
                   _reason="Supported verbatim by licence clause 29 p42; old citation (25.01 p14) wrong."),
    "TG-504": dict(page="30", clause="License clause 3 (Renewal of the License)",
                   _reason="'submit the renewal application 6 (six) months prior to the expiry' is licence clause 3, p30."),
    "TG-505": dict(page="44", clause="License clause 35.01-35.03 (Suspension, Cancellation and Fines)",
                   _reason="All listed grounds are in licence 35.01-35.03 p44."),
    "TG-506": dict(page="6", clause="Clause 4, item (vi)",
                   _reason="'(vi) The licensee has to file for IPO within 03 years' is on p6 (eligibility list); old citation (licence 35) wrong."),
    "TG-509": dict(page="3, 18", clause="Invitation notice item 2; Appendix-3 (Application Information Instructions)",
                   _reason="RJSC/TIN/BIN on p3 (invitation item 2); Memorandum/Articles and Certificate of Incorporation on p18."),
    "TG-510": dict(page="10", clause="Clause 18 (Affidavit)",
                   _reason="'# 18. AFFIDAVIT ... attested by Notary Public ... APPENDIX-5' on p10."),
    "TG-511": dict(page="9, 23", clause="Clause 13.04; Appendix-6 item 2",
                   _reason="Verifier said floor price absent; Appendix-6 item 2 p23: 'The floor price is set at Tk. 25 Crore (BDT 250 million)'."),
    "TG-512": dict(page="23", clause="Appendix-6 item 3",
                   _reason="Appendix-6 item 3 p23: increment Tk 2.5 crore."),
    "TG-513": dict(page="23", clause="Appendix-6 items 11-12",
                   _reason="50% within 10 working days / remaining 50% within 3 months are Appendix-6 items 11-12."),
    "TG-517": dict(page="7", clause="Clause 8.16; License clause 18.06",
                   _reason="'Applicable numbering plan shall be assigned to the licensees by the Commission' = 8.16 p7 (licence 18.06 p38)."),
    # ------------------------------------------------------------------ ICX
    "TG-4": dict(answer="ICX operator licences are issued only to Bangladeshi entities: resident citizens, Non-Resident Bangladeshis (NRB), "
                        "proprietorships, partnerships under the Partnership Act 1932, and companies registered with the Registrar of "
                        "Joint Stock Companies and Firms under the Companies Act 1994.",
                 _reason="Added 'Joint Stock Companies and Firms' as in 10.01 (the OCR drops the year '1994')."),
    "TG-14": dict(page="9; amendment letter 24-01-2018 (physical p59-60)",
                  clause="Clause 16.02(4); Amendment Nos. 14.32.0000.007.52.100.15.118/.119 (24-01-2018)",
                  _reason="Amendment (65.75% -> 50%, effective 01-01-2018) is on physical p59-60, outside the verifier's page window."),
    "TG-15": dict(answer="15 (fifteen) years for the initial term (ICX Licence clause 2.02), renewable for subsequent 5-year terms "
                         "(Licence clause 3). The Guidelines' own clause 6 says only that the duration may be specified herein and/or by the Government.",
                  page="6, 31", clause="Guideline clause 6; Licence clauses 2.02, 3",
                  _reason="Verifier marked WRONG from guideline clause 6 alone; licence 2.02 (p31) states 15 years. Answer clarified."),
    "TG-21": dict(page="7, 31", clause="Guideline 9.05; Licence clause 5 (Systems and Services)",
                  _reason="Verifier said SMS/VMS absent; licence clause 5 (p31) lists 'SMS, VMs or any other value added services'."),
    "TG-22": dict(answer="Yes. Each licensee must float an Initial Public Offer (IPO) as per the policy/guidelines/rules of the Securities "
                         "and Exchange Commission of Bangladesh and other prevailing laws within 3 (three) years from the date of awarding "
                         "the licence, subject to fulfilling the SEC's requirements.",
                  page="9", clause="Clause 15 (Initial Public Offering)",
                  _reason="Evidence is clause 15 p9; 'in the Stock Exchange of Bangladesh' was not in the text."),
    "TG-26": dict(_flag="Clause 4.02 (p5) is OCR-corrupted (sub-clauses b-f unreadable); confirm the disqualification list against the PDF.",
                  _reason="Cannot verify from markdown."),
    "TG-28": dict(page="34", clause="Licence clause 11 (Radio Equipment and Spectrum Charges)",
                  _reason="Exact sentence is in licence clause 11 p34."),
    "TG-29": dict(answer="The licensee must pay a late fee of 15% (fifteen percent) per annum at compound rate on the outstanding amount. "
                         "If the amount with late fee is not paid in full within the stipulated period (originally 60 days; amended to "
                         "30 days by BTRC's letter of 24-01-2018, effective 01-01-2018), the licence may be cancelled.",
                  page="10, 34; amendment letter 24-01-2018 (physical p60)",
                  clause="Clause 16.03(f); Licence clause 8(d); Amendment No. 14.32.0000.007.52.100.15.118",
                  _reason="Amendment table on physical p60 confirms 60 -> 30 days; effective date is 01-01-2018 (not 04-01-2018)."),
    "TG-36": dict(page="6, 18", clause="Clause 5; Appendix-1 section 2(a) (Selection of Successful Offerers)",
                  _reason="Full wording is in Appendix-1 section 2(a) p18."),
    "TG-37": dict(page="13, 26", clause="Clause 25.01; Appendix-3 (Affidavit)",
                  _reason="Appendix-3 (p26) is sworn before a Notary Public, so 'notarized' is supported."),
    "TG-39": dict(page="6, 34; amendment letter 21-10-2020 (physical p62)",
                  _reason="Amended clause 10.01 ('distribute all international traffic equally') is on physical p62."),
    "TG-40": dict(page="amendment letter 21-10-2020 (physical p62)",
                  clause="Amendment No. 14.32.0000.702.42.001.19.546, new clause 6.17",
                  _reason="New clause 6.17 (Common Point / Interconnection Point) found on physical p62."),
    "TG-42": dict(_flag="'Financial' = 21 of 100 marks not found in the OCR text of Appendix-1 (p17-18); check the PDF table.",
                  _reason="Not found in markdown."),
    # ------------------------------------------------------------------ IIG
    "TG-52": dict(answer="No. IIG operator licences are issued only to Bangladeshi entities (resident citizens, NRBs, proprietorships, "
                         "partnerships under the Partnership Act 1932 and companies registered with Joint Stock Companies and Firms under "
                         "the Companies Act 1994). Foreign entities (citizens, companies, subsidiaries or holding companies) are not "
                         "eligible to be owners, directors, shareholders, investors or partners of IIG licensees.",
                  page="8", clause="Clause 10.01 (Eligibility)", query_type="T1",
                  _reason="Old answer said 'Not specified' (so the categoriser typed it T6); 10.01 states it explicitly -> T1."),
    "TG-469": dict(answer="The guidelines do not say a foreign company may apply on its own. They provide only for foreign companies "
                          "applying with Bangladeshi partners, which must submit the foreign company's Certificate of Registration from "
                          "its country of origin.",
                   clause="Invitation notice (advertisement) item 3",
                   _reason="Kept as T6 (absent topic); answer reworded without the evasive preamble; evidence p3 item 3."),
    "TG-68": dict(answer="Each IIG operator will establish the IIG at Dhaka and will have at least 3 (three) PoPs in three of the other "
                         "places listed (Chittagong, Khulna, Sylhet, Barisal, Rajshahi, Gopalgonj, Rangpur, Mymensingh, Comilla and Bogra).",
                  _reason="Text: 'at least 3 (three) PoPs in other three places mentioned above'."),
    # ------------------------------------------------------------------ ISP / infra / VSAT / VTS / NIX amendments (verifier quotes checked)
    "TG-283": dict(answer="In war or a war situation, internal national disorder (including strikes), urgent state affairs or situations "
                          "demanding national security, the Government may use the licensee's equipment and systems for telecommunication "
                          "purposes. In a national emergency it may suspend any particular activity of the licensee, to the extent that "
                          "it does not materially hamper the licensee's business.",
                   _reason="Added the 'not materially hamper the business' qualifier from clause 32."),
    "TG-287": dict(answer="The licensee must use energy-efficient, environment-friendly network equipment (Green Technology), ensure proper "
                          "safety for health-hazard issues of its BTS and other installations, and take precautions against all types of "
                          "radiation harmful to the environment and public health.",
                   _reason="Added the BTS health-hazard safety duty from clause 35."),
    "TG-124": dict(answer="All operators shall publish detailed information on the passive infrastructure available for sharing with other "
                          "operators on their websites, and the list shall be updated monthly.",
                   _reason="Added the monthly update requirement from 4.9."),
    "TG-362": dict(answer="The application/processing fee, enlistment fee and renewal fee for VSAT RT User enlistment are all free "
                          "(national or foreign satellite). Radio Equipment and Spectrum Licence fees under Clause 18 still apply.",
                   clause="Clause 21.03 (VSAT RT User Enlistment Fee)",
                   _reason="21.03 table: items 1-3 free, item 4 'As described in Clause 18'."),
    "TG-368": dict(answer="Appendix-3 lists the mandatory documents/information, including the Letter of Application, the Application Form, "
                          "applicant and shareholder details, licence history, telecom sector experience, technical details of the "
                          "proposed system, business/incorporation documents, tax clearance certificates and an undertaking that the "
                          "applicant is not a bank defaulter.",
                   clause="Appendix-3 (Mandatory Documents/Information, VSAT HUB Operator)",
                   _reason="Appendix-3 specifies an undertaking about not being a bank defaulter; 'non-judicial stamp' not in text."),
    "TG-374": dict(answer="If operators fail to resolve their differences or disputes among themselves, the licensee may refer the matter to "
                          "the Commission; the Commission's decision is binding on the parties concerned.",
                   clause="Clause 28",
                   _reason="Added the condition that operators first fail to settle among themselves (clause 28)."),
    "TG-299": dict(answer="\"Gross revenue\" means turnover or gross income exclusive of trade discount, shown on invoice of bills, derived "
                          "from sale of goods or from rendering, giving or supplying services or benefits or from execution of contracts, "
                          "for the licensed services or business.",
                   _reason="Quoted verbatim from Schedule-1."),
    "TG-337": dict(answer="Quarterly: the type and capacity of its installations, number of active subscribers, number and type of end-user "
                          "connectivity, pending demand, QoS reports, traffic data of each installation, and the type and capacity of "
                          "transmission links owned and taken on lease.",
                   _reason="Added the transmission-links item from 7.02."),
    "TG-155": dict(answer="An applicant is disqualified if it (or any owner, director or partner) is insane; was sentenced to 2+ years' "
                          "imprisonment and 5 years have not elapsed since release; was sentenced for an offence under the Act and 5 years "
                          "have not elapsed since release; has been declared bankrupt and not discharged; has been declared a defaulter "
                          "loanee by a bank/Bangladesh Bank; had a licence cancelled in the last 5 years; or is being prosecuted for violations.",
                   _reason="Added the 5-year and not-discharged qualifiers from 5.04."),
    # ------------------------------------------------------------------ verifier citation suggestions the text search could
    # not confirm automatically (clause labels without numbers); each evidence quote checked by hand on the page
    "TG-11": dict(page="9; amendment letter 11-12-2013 (physical p58)",
                  _reason="Amended fee (Tk 1.25 crore from 2014) is on physical p58."),
    "TG-75": dict(page="17", clause="Appendix-1 (Total Marks)", _reason="'Total Marks 100' row is on p17."),
    "TG-251": dict(_reason="Checked: Appendix-3 Section E on p28-29 lists the documents; citation already right."),
    "TG-137": dict(page="7", clause="Infrastructure Sharing Form A", _reason="Form A heading on p7."),
    "TG-138": dict(page="7", clause="Infrastructure Sharing Form A, section 1", _reason="Form A section 1 on p7."),
    "TG-140": dict(page="8", clause="Infrastructure Sharing Form B", _reason="Form B heading on p8."),
    "TG-141": dict(page="8", clause="Infrastructure Sharing Form B, section 3 (Details of Approval)", _reason="Form B section 3 on p8."),
    "TG-142": dict(page="9", clause="Infrastructure Sharing Form B, section 4 (Details of Rejection)", _reason="Form B section 4 on p9."),
    "TG-351": dict(clause="Clause 42 (Definitions)", _reason="VSAT-HUB definition is clause 42 on p27."),
    "TG-355": dict(clause="Clause 5(i)", _reason="Eligibility text is 5(i) on p6."),
    "TG-356": dict(clause="Clause 5(ii)", _reason="'issued to all, irrespective of Bangladeshi or foreign' is 5(ii) on p6."),
    "TG-357": dict(clause="Clause 5(iv)", _reason="Embassies etc. eligible for VSAT USER licence: 5(iv) on p7."),
    "TG-375": dict(clause="Clause 36", _reason="BS-1 launch (12 May 2018) is clause 36 on p21."),
    "TG-153": dict(answer="No. The NIX licence is issued only to Bangladeshi entities (resident citizens, NRBs, proprietorships, "
                          "partnerships and companies registered under 'Joint Stock of Companies and Firms' under the Companies Act 1994).",
                   _reason="Removed the evasive 'Not specified' preamble; 6.03 answers the question directly."),
    "TG-247": dict(answer="No. Mobile operators licensed by the Commission, any of their existing shareholders (foreign or Bangladeshi), and "
                          "any other company or person who is a partner, director or shareholder of a licensed mobile operator are not "
                          "eligible to apply for an ISP licence.",
                   _reason="Removed the evasive 'Not specified' preamble; 7.4 answers the question directly."),
    # ------------------------------------------------------------------ later instruments (answers right for their own document)
    "TG-261": dict(later_instrument_note="BTRC Fee Circular of 07-11-2021 (item 8) later set late-payment interest for ISP licences at "
                                         "12.5% per annum from default to payment; 15% is the ISP Guidelines (2020) clause 16.4 rate.",
                   _reason="Supersession found against Fee circular."),
    "TG-364": dict(later_instrument_note="The earlier BTRC Fee Circular of 07-11-2021 (item 8) set 12.5% p.a. for VSAT licences; the VSAT "
                                         "Guidelines (11-01-2022) are later and state 15%.",
                   _reason="Date conflict with Fee circular noted."),
    # ------------------------------------------------------------------ RFC / Satellite / Submarine
    "RSS-54": dict(query_type="T5", source_documents="Submarine_cable; Fee",
                   answer="The SC guideline itself never mentions VAT (clauses 6.1-6.5 and Licence clause 4 state amounts in Taka only). "
                          "BTRC's Fee Circular of 07-11-2021 (item 15) says fees and charges payable against all licences approved by the "
                          "Commission exclude 15% VAT, which the operator pays to the Commission with the fee. So 15% VAT is payable on "
                          "top of the Tk 10 crore acquisition fee and Tk 3 crore annual fee.",
                   page="Submarine_cable p10; Fee p4", clause="SC 6.1-6.5; Fee Circular item 15",
                   reasoning_type="Gap-filling from a general circular",
                   pitfall="The SC guideline alone suggests 'not stated'; the VAT rule sits in a general fee circular.",
                   _reason="Was T6 'not answerable', but Fee Circular item 15 answers it at corpus level."),
    "RSS-156": dict(question="Does the 2024 Radio Frequency Charges notification itself state any late-payment penalty or VAT for its charges?",
                    later_instrument_note="BTRC Fee Circular 07-11-2021 item 15 says fees/charges against all licences approved by the "
                                          "Commission exclude 15% VAT; whether that covers these Government-notified radio charges is not stated.",
                    _flag="Decide whether Fee Circular item 15 (15% VAT) applies to RFC charges; if yes, convert to T5.",
                    _reason="Rescoped to the notification itself because the corpus has a general VAT rule."),
    "RSS-75": dict(later_instrument_note=RFC_TTC, _reason="Supersession by RFC 2024."),
    "RSS-90": dict(later_instrument_note=RFC_TTC + " Under it, 500 kHz main + standby = Tk 20,00,000 + Tk 5,00,000.",
                   _reason="Supersession by RFC 2024."),
    # ------------------------------------------------------------------ ICT_policy / BPO / CMS
    "IBC-2": dict(page="13", _reason="Page missing in the sheet; evidence location is p13."),
    "IBC-27": dict(clause="3.10", _reason="Form CC2 sentence is clause 3.10 (sheet said 3.1)."),
    "IBC-59": dict(clause="15.10", _reason="Frequency revocation grounds are 15.10 (sheet said 15.1)."),
    "IBC-34": dict(later_instrument_note=FEE_BPO, _reason="Supersession by Fee circular."),
    "IBC-50": dict(query_type="T5", source_documents="BPO; Fee",
                   answer="The BPO/Call Center Instructions (2013) state no renewal fee: clause 3.3 sets a one-time Tk 5,000 fee for the "
                          "initial 5-year term and 3.4 allows renewal for further 5-year terms. BTRC's Fee Circular of 07-11-2021 "
                          "(item 9(b)) sets the Registration Certificate renewal fee at Tk 15,000 for 5 years, plus 15% VAT (item 15).",
                   page="BPO p5; Fee p2, p4", clause="BPO 3.3, 3.4; Fee Circular item 9(b), item 15",
                   reasoning_type="Gap-filling from a later circular",
                   pitfall="The BPO instruction alone gives 'Not Found'; the renewal fee is in the 2021 Fee circular.",
                   _reason="Was T6 'Not Found', but Fee Circular item 9(b) answers it."),
    "IBC-76": dict(later_instrument_note="The earlier 4G/LTE licence (clause 11.01) set an initial 20 Mbps minimum downlink speed; "
                                         "the CMS Guidelines replace the 4G/LTE guidelines (52.11) and state no figure.",
                   _reason="Context for a T6 item whose topic appears in another document."),
    # ------------------------------------------------------------------ cross-document fixes suggested by the pitfall checks
    "X-37": dict(pitfall="Assuming the BPO instruction also requires an NTMC LI connection: it only grants authorized law enforcing "
                         "agencies the right to intercept (BPO 6.6), while CMS 25.05.01 requires a connection to NTMC's LI system.",
                 _reason="Pitfall check: original pitfall wording was inverted."),
    "X-39": dict(answer="BPO registration: Taka 5,000 one-time fee for an initial 5-year term, renewable in 5-year terms (3.3, 3.4). CMS "
                        "licence: valid for fifteen years (10.01), with an Annual License Fee of BDT 10 crore paid every year in advance "
                        "(13.02), plus revenue sharing of 5.5% and a Social Obligation Fund contribution of 1% of annual audited gross "
                        "revenue and the annual spectrum fee (13.01).",
                 later_instrument_note=FEE_BPO,
                 _reason="Pitfall check asked to add 5.5% and 1%; BPO fee superseded by Fee circular."),
    "X-42": dict(pitfall="Looking for a fee in the ICT Policy (it has none), or assuming every domestic call center is exempt: BPO 3.5 "
                         "exempts only an entity running a call center for its own customers within the country.",
                 later_instrument_note=FEE_BPO,
                 _reason="Pitfall check asked to tighten wording; BPO fee superseded by Fee circular."),
    "X-44": dict(clause="BPO: 6.1 (6. Requirement to Furnish Information); CMS: 25.07.01-25.07.02 (25.07 Information and Inspection)",
                 _reason="Pitfall check: copying records is 25.07.02."),
}
