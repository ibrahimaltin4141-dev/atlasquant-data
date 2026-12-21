# --- NİTELİKSEL & OLAY VERİSİ (Haberler & Bilanço Takvimi) ---
            events = {
                "nextEarnings": None,
                "news": [],
                "filingsUrl": (
                    f"https://www.kap.org.tr/tr/bist-sirketler"
                    if market == "BIST"
                    else f"https://www.sec.gov/edgar/search/#/entityName={sym}"
                ),
            }

            try:
                cal = t.calendar
                if isinstance(cal, dict) and cal.get("Earnings Date"):
                    ed = cal["Earnings Date"]
                    events["nextEarnings"] = str(ed[0])[:10] if isinstance(ed, list) and ed else str(ed)[:10]
            except Exception as ce:
                print(f"  -> calendar hatası ({sym}): {ce}")

            try:
                raw_news = t.news or []
                for n in raw_news[:6]:
                    content = n.get("content", {}) if isinstance(n.get("content"), dict) else {}
                    title = n.get("title") or content.get("title")
                    link = n.get("link") or (content.get("canonicalUrl", {}) or {}).get("url")
                    pub = n.get("publisher") or (content.get("provider", {}) or {}).get("displayName")
                    if title:
                        events["news"].append({
                            "title": title,
                            "publisher": pub or "Haber",
                            "url": link or events["filingsUrl"],
                        })
            except Exception as ne:
                print(f"  -> news hatası ({sym}): {ne}")
