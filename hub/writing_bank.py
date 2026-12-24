"""Curated IELTS Writing Task 1 & 2 prompt bank + Cambridge OCR prompt loader + Reading band estimator."""
import json
import os
import re

CHART_FILE_RE = re.compile(r"^[a-z0-9_-]+\.png$")

TASK1_CHECKLIST = [
    "Write at least 150 words (target 170–190).",
    "Paraphrase the prompt in 1 clear introduction sentence.",
    "Include a clear OVERVIEW (main trends/changes, NO specific numbers).",
    "Group key numbers/comparisons cleanly into 2 body paragraphs.",
    "Check basic tenses (past vs present vs future projections).",
]

TASK2_CHECKLIST = [
    "Write at least 250 words (target 270–300).",
    "Answer ALL parts of the question directly in your introduction.",
    "One clear main idea per body paragraph + 1 simple example.",
    "Use simple, accurate connectors (Firstly, However, For example, As a result).",
    "Double-check subject-verb agreement, articles (a/an/the), and basic tenses.",
]

WRITING_TASK1 = [
    {
        "id": "t1-line-internet",
        "task": "task1",
        "title": "Line Graph — Internet Users (2005–2020)",
        "type": "Line graph",
        "camRef": "Sample Practice",
        "prompt": (
            "The line graph shows the percentage of households with high-speed internet access "
            "in three countries (Country A, Country B, and Country C) between 2005 and 2020. "
            "Summarise the information by selecting and reporting the main features, and make "
            "comparisons where relevant."
        ),
        "chartFile": "",
        "checklist": TASK1_CHECKLIST,
    },
    {
        "id": "t1-bar-transport",
        "task": "task1",
        "title": "Bar Chart — Ways People Travel to Work",
        "type": "Bar chart",
        "camRef": "Sample Practice",
        "prompt": (
            "The bar chart compares the percentages of people commuting by car, bus, train, "
            "bicycle, and on foot in one city in 2010 and 2022. "
            "Summarise the information by selecting and reporting the main features, and make "
            "comparisons where relevant."
        ),
        "chartFile": "",
        "checklist": TASK1_CHECKLIST,
    },
    {
        "id": "t1-table-spending",
        "task": "task1",
        "title": "Table — Monthly Student Spending",
        "type": "Table",
        "camRef": "Sample Practice",
        "prompt": (
            "The table gives information about the average monthly expenditure (in dollars) "
            "on accommodation, food, transport, and leisure by university students in four cities. "
            "Summarise the information by selecting and reporting the main features, and make "
            "comparisons where relevant."
        ),
        "chartFile": "",
        "checklist": TASK1_CHECKLIST,
    },
    {
        "id": "t1-pie-energy",
        "task": "task1",
        "title": "Pie Charts — Electricity Production",
        "type": "Pie chart",
        "camRef": "Sample Practice",
        "prompt": (
            "The two pie charts show the proportion of electricity generated from coal, gas, "
            "nuclear, solar, and wind power in 2000 and 2023 in a European country. "
            "Summarise the information by selecting and reporting the main features, and make "
            "comparisons where relevant."
        ),
        "chartFile": "",
        "checklist": TASK1_CHECKLIST,
    },
    {
        "id": "t1-map-park",
        "task": "task1",
        "title": "Maps — Changes to a Local Park",
        "type": "Map",
        "camRef": "Sample Practice",
        "prompt": (
            "The maps below show a public park in 1995 and how it looks today. "
            "Summarise the information by selecting and reporting the main features, and make "
            "comparisons where relevant."
        ),
        "chartFile": "",
        "checklist": TASK1_CHECKLIST,
    },
    {
        "id": "t1-process-recycle",
        "task": "task1",
        "title": "Process — Recycling Plastic Bottles",
        "type": "Process",
        "camRef": "Sample Practice",
        "prompt": (
            "The diagram illustrates the process of recycling used plastic bottles into new products. "
            "Summarise the information by selecting and reporting the main features, and make "
            "comparisons where relevant."
        ),
        "chartFile": "",
        "checklist": TASK1_CHECKLIST,
    },
]

WRITING_TASK2 = [
    {
        "id": "t2-remote-work",
        "task": "task2",
        "title": "Working from Home (Adv/Disadv)",
        "type": "Advantages / Disadvantages",
        "camRef": "Cam 18 Style",
        "prompt": (
            "In many countries, more employees are now working from home instead of going to an office. "
            "Do the advantages of this development outweigh the disadvantages?"
        ),
        "checklist": TASK2_CHECKLIST,
    },
    {
        "id": "t2-public-transport",
        "task": "task2",
        "title": "Free Public Transport (Opinion)",
        "type": "Opinion",
        "camRef": "Cam 19 Style",
        "prompt": (
            "Some people think that public transport should be made free of charge in order to reduce "
            "traffic congestion and pollution. To what extent do you agree or disagree?"
        ),
        "checklist": TASK2_CHECKLIST,
    },
    {
        "id": "t2-technology-children",
        "task": "task2",
        "title": "Children & Screen Time (Problem/Solution)",
        "type": "Problem / Solution",
        "camRef": "Cam 17 Style",
        "prompt": (
            "Many children today spend too much time using smartphones and computers and less time "
            "doing physical activities. What are the main causes of this problem, and what solutions "
            "can be taken?"
        ),
        "checklist": TASK2_CHECKLIST,
    },
    {
        "id": "t2-university-vs-work",
        "task": "task2",
        "title": "University vs Direct Work (Discussion)",
        "type": "Discussion",
        "camRef": "Cam 16 Style",
        "prompt": (
            "Some people believe that young people should go straight to university after finishing "
            "school, while others think it is better to work for a few years first. "
            "Discuss both these views and give your own opinion."
        ),
        "checklist": TASK2_CHECKLIST,
    },
    {
        "id": "t2-plastic-waste",
        "task": "task2",
        "title": "Reducing Plastic Waste (Two-part)",
        "type": "Two-part",
        "camRef": "Cam 19 Style",
        "prompt": (
            "Despite growing awareness of environmental damage, many people still buy products "
            "packaged in single-use plastic. Why does this happen, and what can governments and "
            "individuals do to change this habit?"
        ),
        "checklist": TASK2_CHECKLIST,
    },
    {
        "id": "t2-local-shops",
        "task": "task2",
        "title": "Online Shopping vs Local Shops (Opinion)",
        "type": "Opinion",
        "camRef": "Cam 15 Style",
        "prompt": (
            "Online shopping is rapidly replacing traditional local shops in towns and cities. "
            "Is this a positive or negative development overall?"
        ),
        "checklist": TASK2_CHECKLIST,
    },
    {
        "id": "t2-city-parks",
        "task": "task2",
        "title": "Green Spaces vs Housing (Discussion)",
        "type": "Discussion",
        "camRef": "Cam 17 Style",
        "prompt": (
            "Some people argue that cities should use empty land to build more housing, while others "
            "believe it should be turned into parks and green spaces. "
            "Discuss both views and give your opinion."
        ),
        "checklist": TASK2_CHECKLIST,
    },
    {
        "id": "t2-ai-education",
        "task": "task2",
        "title": "Learning Languages Online (Opinion)",
        "type": "Opinion",
        "camRef": "Cam 18 Style",
        "prompt": (
            "In the future, online apps and AI tutors will completely replace human teachers in "
            "language classrooms. To what extent do you agree or disagree?"
        ),
        "checklist": TASK2_CHECKLIST,
    },
    {
        "id": "t2-healthy-lifestyle",
        "task": "task2",
        "title": "Fast Food & Health (Problem/Solution)",
        "type": "Problem / Solution",
        "camRef": "Cam 16 Style",
        "prompt": (
            "The consumption of fast food has increased dramatically in many countries, leading to "
            "more health problems. Why is fast food so popular, and how can people be encouraged to "
            "eat more healthily?"
        ),
        "checklist": TASK2_CHECKLIST,
    },
    {
        "id": "t2-travel-culture",
        "task": "task2",
        "title": "International Tourism (Adv/Disadv)",
        "type": "Advantages / Disadvantages",
        "camRef": "Cam 15 Style",
        "prompt": (
            "International tourism has become cheaper and more accessible than ever before. "
            "Do the advantages of international tourism outweigh the disadvantages for local communities?"
        ),
        "checklist": TASK2_CHECKLIST,
    },
]


def _clean_cam_prompt(raw, is_task1=False):
    """Strip Cambridge header boilerplate and trailing OCR chart-axis garbage (handles missing spaces)."""
    text = str(raw or "").replace("\r", "\n").strip()
    if not text:
        return ""
    marker = r"Write\s*at\s*least\s*150\s*words\.?" if is_task1 else r"Write\s*at\s*least\s*250\s*words\.?"
    m_end = re.search(marker, text, re.IGNORECASE)
    if m_end:
        text = text[:m_end.end()].strip()

    cleaned_lines = []
    skip_head = True
    for ln in text.splitlines():
        s = ln.strip()
        if not s:
            if cleaned_lines and cleaned_lines[-1] != "":
                cleaned_lines.append("")
            continue
        if skip_head and re.match(
            r"^(?:Test\s*[1-4]|WRITING|WRITING\s*TASK\s*[12]|You\s*should\s*spend\s*about\s*\d+\s*minutes\s*on\s*this\s*task\.?|Writing)$",
            s, re.IGNORECASE
        ):
            continue
        skip_head = False
        if re.match(r"^https?://", s, re.IGNORECASE) or re.fullmatch(r"\d{1,3}|p\.\d+", s, re.IGNORECASE):
            continue
        cleaned_lines.append(s)
    return "\n".join(cleaned_lines).strip()


def load_prompts(pack_dir):
    """Return built-in Writing Task 1 & 2 prompts merged with OCR-extracted Cam prompts."""
    task1 = [dict(p, chartUrl="") for p in WRITING_TASK1]
    task2 = [dict(p) for p in WRITING_TASK2]
    extracted_speaking = []

    if pack_dir:
        pfile = os.path.join(pack_dir, "prompts.json")
        if os.path.isfile(pfile):
            try:
                with open(pfile, encoding="utf-8") as f:
                    data = json.load(f)
                for p in data.get("writingTask1", []):
                    cf = str(p.get("chartFile") or "").strip()
                    item = {
                        "id": str(p.get("id") or ""),
                        "book": p.get("book"),
                        "test": p.get("test"),
                        "task": "task1",
                        "title": str(p.get("title") or "Cambridge Task 1"),
                        "type": str(p.get("type") or "Cambridge OCR"),
                        "camRef": str(p.get("camRef") or "Cambridge"),
                        "prompt": _clean_cam_prompt(p.get("prompt") or "", is_task1=True),
                        "chartFile": cf,
                        "chartUrl": f"/api/practice/chart/{cf}" if cf and CHART_FILE_RE.fullmatch(cf) else "",
                        "checklist": TASK1_CHECKLIST,
                    }
                    if item["id"] and (item["prompt"] or item["chartUrl"]):
                        task1.insert(0, item)
                for p in data.get("writingTask2", []):
                    item = {
                        "id": str(p.get("id") or ""),
                        "book": p.get("book"),
                        "test": p.get("test"),
                        "task": "task2",
                        "title": str(p.get("title") or "Cambridge Task 2"),
                        "type": str(p.get("type") or "Cambridge OCR"),
                        "camRef": str(p.get("camRef") or "Cambridge"),
                        "prompt": _clean_cam_prompt(p.get("prompt") or "", is_task1=False),
                        "checklist": TASK2_CHECKLIST,
                    }
                    if item["id"] and item["prompt"]:
                        task2.insert(0, item)
                extracted_speaking = data.get("speaking", []) if isinstance(data.get("speaking"), list) else []
            except (OSError, json.JSONDecodeError):
                pass

    return {
        "task1": task1,
        "task2": task2,
        "extractedSpeaking": extracted_speaking,
    }


def chart_path(pack_dir, filename):
    if not pack_dir or not isinstance(filename, str) or not CHART_FILE_RE.fullmatch(filename):
        return None
    base = os.path.realpath(os.path.join(pack_dir, "charts"))
    target = os.path.realpath(os.path.join(base, filename))
    if not target.startswith(base + os.sep) or not os.path.isfile(target):
        return None
    return target


def estimate_reading_band(correct, total=40):
    """Official IELTS Academic Reading band conversion (scales single passages to /40)."""
    try:
        c = max(0, int(correct))
        t = max(1, int(total))
    except (TypeError, ValueError):
        return None
    c = min(c, t)
    scaled = c if t == 40 else round((c / t) * 40)
    if scaled >= 39:
        return 9.0
    if scaled >= 37:
        return 8.5
    if scaled >= 35:
        return 8.0
    if scaled >= 33:
        return 7.5
    if scaled >= 30:
        return 7.0
    if scaled >= 27:
        return 6.5
    if scaled >= 23:
        return 6.0
    if scaled >= 19:
        return 5.5
    if scaled >= 15:
        return 5.0
    if scaled >= 13:
        return 4.5
    if scaled >= 10:
        return 4.0
    if scaled >= 6:
        return 3.5
    return 3.0
