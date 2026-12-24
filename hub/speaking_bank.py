"""Curated IELTS Speaking prompt bank for Band 5.5 -> 6.5 (Simple & Fluent).

Three modes:
  - warmup: 8 everyday Free Talk topics to warm up speaking flow
  - tense:  6 Tense Reflex Drills mixing basic tenses explicitly
  - mock:  12 IELTS Part 1-2-3 mock sets (Cambridge 15-19 style)
"""

WARMUP_TOPICS = [
    {
        "id": "work-study",
        "title": "Work & Study",
        "level": "Easy",
        "starter": "What do you usually do on a typical weekday morning?",
        "followUps": [
            "What part of your work or study do you enjoy the most?",
            "Was your schedule very different two years ago?",
            "Do you think you will change your routine next year?",
            "How do you usually relax after a busy day?",
        ],
    },
    {
        "id": "hometown",
        "title": "Hometown & Neighbourhood",
        "level": "Easy",
        "starter": "Tell me a little bit about the area where you live right now.",
        "followUps": [
            "What do you like most about your neighbourhood?",
            "Has your hometown changed much since you were a child?",
            "Is there a good place nearby to meet friends?",
            "Would you like to live somewhere quieter in the future?",
        ],
    },
    {
        "id": "daily-routine",
        "title": "Daily Routine & Habits",
        "level": "Easy",
        "starter": "Are you a morning person or a night person? Why?",
        "followUps": [
            "What is the first thing you do after waking up?",
            "Did you sleep well last night?",
            "What new healthy habit have you tried recently?",
            "How do you keep yourself focused during the afternoon?",
        ],
    },
    {
        "id": "food-cooking",
        "title": "Food & Cooking",
        "level": "Easy",
        "starter": "What kind of food do you eat most often during the week?",
        "followUps": [
            "Do you prefer cooking at home or eating out with friends?",
            "What was the last meal you cooked yourself?",
            "Have you ever tried food from another country that surprised you?",
            "Is there any dish you would like to learn how to cook?",
        ],
    },
    {
        "id": "weekends-hobbies",
        "title": "Weekends & Free Time",
        "level": "Easy",
        "starter": "What do you usually do to unwind at the weekend?",
        "followUps": [
            "What did you do last weekend?",
            "Do you prefer spending free time alone or with other people?",
            "Have you picked up any new hobbies over the past year?",
            "What are your plans for this coming weekend?",
        ],
    },
    {
        "id": "tech-phones",
        "title": "Technology & Phones",
        "level": "Medium",
        "starter": "Which app on your phone do you use the most every day?",
        "followUps": [
            "How has technology made your daily life easier?",
            "Have you ever spent a whole day without using your phone?",
            "Do you think people use their phones too much in cafes?",
            "What kind of tech tool do you think will be popular in five years?",
        ],
    },
    {
        "id": "travel-places",
        "title": "Travel & Short Trips",
        "level": "Medium",
        "starter": "Do you prefer travelling to the beach or to the mountains?",
        "followUps": [
            "Where did you go on your last holiday?",
            "What did you enjoy most about that trip?",
            "Have you ever travelled completely on your own?",
            "Where are you planning to visit next time you have a break?",
        ],
    },
    {
        "id": "health-exercise",
        "title": "Health & Exercise",
        "level": "Medium",
        "starter": "What do you usually do to stay healthy and active?",
        "followUps": [
            "Did you play any sports when you were at school?",
            "What stops people from exercising regularly nowadays?",
            "Have you walked or cycled anywhere this week?",
            "What small health change would you like to make next month?",
        ],
    },
]

TENSE_DRILLS = [
    {
        "id": "past-vs-present",
        "title": "Past Simple vs Present Simple",
        "desc": "Switch cleanly between everyday habits (V1/V-s) and finished past events (V2/did).",
        "prompts": [
            {"q": "What did you eat for dinner yesterday evening?", "targetTense": "Past Simple", "hint": "Use ate, cooked, ordered, had, went"},
            {"q": "What do you usually eat for breakfast on weekdays?", "targetTense": "Present Simple", "hint": "Use usually + eat, drink, make, buy"},
            {"q": "Who did you talk to most often last week?", "targetTense": "Past Simple", "hint": "Use talked, texted, met, called"},
            {"q": "How do you usually stay in touch with your family?", "targetTense": "Present Simple", "hint": "Use call, message, visit, video chat"},
            {"q": "Where did you go the last time you had a day off?", "targetTense": "Past Simple", "hint": "Use went, stayed, visited, spent"},
            {"q": "How do you normally spend a quiet Sunday?", "targetTense": "Present Simple", "hint": "Use stay, read, watch, clean, relax"},
        ],
    },
    {
        "id": "perf-vs-past",
        "title": "Present Perfect vs Past Simple",
        "desc": "Use have/has + V3 for life experience, then switch to V2 when giving a specific time.",
        "prompts": [
            {"q": "Have you ever tried learning another foreign language?", "targetTense": "Present Perfect", "hint": "Start with Yes, I have tried... / No, I have never..."},
            {"q": "When did you first start studying English?", "targetTense": "Past Simple", "hint": "Give a specific time: I started in... / when I was..."},
            {"q": "What is the most useful skill you have learned recently?", "targetTense": "Present Perfect", "hint": "Use I have learned / I've improved..."},
            {"q": "Have you visited any new cafes or restaurants this month?", "targetTense": "Present Perfect", "hint": "Use I have visited / I haven't had time yet"},
            {"q": "Tell me about the last movie you watched in a cinema.", "targetTense": "Past Simple", "hint": "Use watched, went, liked, thought"},
            {"q": "Has your city changed a lot in the last ten years?", "targetTense": "Present Perfect", "hint": "Use has become, has built, have opened"},
        ],
    },
    {
        "id": "future-vs-present",
        "title": "Future (going to / will) + Present",
        "desc": "Talk clearly about plans (be going to), predictions (will), and current habits.",
        "prompts": [
            {"q": "What are you going to do right after this practice session?", "targetTense": "be going to", "hint": "Use I'm going to + base verb"},
            {"q": "Do you think more people will work from home in the future?", "targetTense": "will", "hint": "Use I think people will..."},
            {"q": "What time do you usually go to bed on a workday?", "targetTense": "Present Simple", "hint": "Use usually go, try to sleep"},
            {"q": "What are your plans for the next long holiday?", "targetTense": "be going to", "hint": "Use I'm going to visit / stay / travel"},
            {"q": "How will your life change after you get your IELTS score?", "targetTense": "will", "hint": "Use I will apply, I will feel, it will help"},
            {"q": "What skill are you trying to improve right now?", "targetTense": "Present Continuous", "hint": "Use I'm practising / I'm working on..."},
        ],
    },
    {
        "id": "mixed-4",
        "title": "Mixed 4 Basic Tenses",
        "desc": "Rapid switching across Present Simple, Past Simple, Present Perfect, and Future.",
        "prompts": [
            {"q": "How do you normally get to work or school?", "targetTense": "Present Simple", "hint": "Keep verbs in present simple (take, ride, drive)"},
            {"q": "What made you smile or laugh yesterday?", "targetTense": "Past Simple", "hint": "Use made, saw, heard, talked, laughed"},
            {"q": "Have you ever lost something important?", "targetTense": "Present Perfect", "hint": "Start with Yes, I have lost... / Actually, I once lost..."},
            {"q": "What did you do when you realised it was missing?", "targetTense": "Past Simple", "hint": "Sequence past verbs: looked, called, went back"},
            {"q": "Are you planning to buy anything big this year?", "targetTense": "Present Continuous / going to", "hint": "Use I'm planning to / I'm going to save for"},
            {"q": "Have you finished all your main tasks for today?", "targetTense": "Present Perfect", "hint": "Use I've finished / I haven't finished... yet"},
            {"q": "Do you think paper books will disappear completely?", "targetTense": "will", "hint": "Use I think they will / probably won't"},
            {"q": "Why do people enjoy reading before going to sleep?", "targetTense": "Present Simple", "hint": "Use helps, makes, feel, relax"},
        ],
    },
    {
        "id": "past-story",
        "title": "Past Simple Storytelling",
        "desc": "Keep every verb consistently in the past when telling a short personal story.",
        "prompts": [
            {"q": "Tell me about a time you arrived late for something important.", "targetTense": "Past Simple", "hint": "Check every verb: woke up, missed, arrived, apologized"},
            {"q": "What was your favourite subject when you were in high school?", "targetTense": "Past Simple", "hint": "Use was, liked, enjoyed, had a great teacher"},
            {"q": "Describe a memorable birthday you celebrated.", "targetTense": "Past Simple", "hint": "Use celebrated, invited, ate, received, felt"},
            {"q": "Tell me about the last time you helped someone.", "targetTense": "Past Simple", "hint": "Use helped, carried, explained, thanked"},
            {"q": "Did you enjoy your most recent holiday? Why or why not?", "targetTense": "Past Simple", "hint": "Use enjoyed, went, stayed, was crowded / relaxing"},
            {"q": "Tell me about a small problem you solved recently.", "targetTense": "Past Simple", "hint": "Use had a problem, tried, fixed, worked"},
        ],
    },
    {
        "id": "used-to-vs-now",
        "title": "Past Habits (used to) vs Now",
        "desc": "Contrast what you did before (used to + V1) with what you do today (Present Simple).",
        "prompts": [
            {"q": "What games did you use to play as a child?", "targetTense": "used to + V1", "hint": "Use I used to play... / We used to go..."},
            {"q": "What do you do for fun now compared with ten years ago?", "targetTense": "Present Simple", "hint": "Contrast: Now I mostly... instead of..."},
            {"q": "Did you use to enjoy waking up early during school days?", "targetTense": "used to / Past Simple", "hint": "Remember negative: I didn't use to like..."},
            {"q": "Have your food tastes changed since you were a teenager?", "targetTense": "Present Perfect", "hint": "Use have changed, I have started liking..."},
            {"q": "What music did you use to listen to a few years ago?", "targetTense": "used to + V1", "hint": "Use I used to listen to..."},
            {"q": "Will your hobbies change again when you get older?", "targetTense": "will", "hint": "Use I think I will spend more time..."},
        ],
    },
]

MOCK_SETS = [
    {
        "id": "mock-park-nature",
        "title": "Parks & Outdoor Activities",
        "camRef": "Cam 19 Style",
        "part1": [
            "Do you often visit parks near your home?",
            "What do you usually do when you go to a park?",
            "Did you visit parks often when you were a child?",
            "Are green spaces important in a big city?",
        ],
        "part2": {
            "prompt": "Describe a park or garden in your city that you enjoy visiting.",
            "bullets": [
                "Where it is located",
                "How often you go there",
                "What people usually do there",
                "And explain why you like this place so much.",
            ],
        },
        "part3": [
            "Why do many people in cities feel stressed nowadays?",
            "Should governments spend more money building public parks?",
            "How can local communities encourage children to play outside more?",
            "Do you think outdoor activities will become more popular in the future?",
        ],
    },
    {
        "id": "mock-learning-skill",
        "title": "Learning a New Skill",
        "camRef": "Cam 18 Style",
        "part1": [
            "What new skills do you want to learn in the near future?",
            "Do you prefer learning by reading or by watching videos?",
            "Have you ever learned something useful from a friend?",
            "Is it easier to learn new skills when you are young?",
        ],
        "part2": {
            "prompt": "Describe a practical skill that you learned recently (for example cooking, driving, or using software).",
            "bullets": [
                "What the skill is",
                "How and where you learned it",
                "How long it took you to get better",
                "And explain why this skill is useful to you.",
            ],
        },
        "part3": [
            "What practical skills should schools teach teenagers today?",
            "Why do some adults stop learning new things after graduation?",
            "Has the internet changed the way people learn new skills?",
            "Do online courses work as well as face-to-face classes?",
        ],
    },
    {
        "id": "mock-music",
        "title": "Music & Concerts",
        "camRef": "Cam 19 Style",
        "part1": [
            "What type of music do you usually listen to?",
            "Do you prefer listening to music alone or with friends?",
            "Have you ever played a musical instrument?",
            "When do you usually listen to music during the day?",
        ],
        "part2": {
            "prompt": "Describe a song or a piece of music that you really like.",
            "bullets": [
                "What kind of music it is",
                "When you first heard it",
                "How it makes you feel",
                "And explain why you like it more than other songs.",
            ],
        },
        "part3": [
            "Why is music popular in every culture around the world?",
            "Do young people and older people enjoy different styles of music?",
            "Should children be required to learn music at school?",
            "How has streaming changed the way people discover new artists?",
        ],
    },
    {
        "id": "mock-work-balance",
        "title": "Daily Work & Study Routine",
        "camRef": "Cam 17 Style",
        "part1": [
            "Do you work or are you a student?",
            "What do you like best about your daily schedule?",
            "Is there anything you would like to change about your routine?",
            "How do you usually plan your week?",
        ],
        "part2": {
            "prompt": "Describe a busy day you had recently that ended well.",
            "bullets": [
                "When this day happened",
                "What you had to do that day",
                "Who helped you or worked with you",
                "And explain why you felt happy at the end of the day.",
            ],
        },
        "part3": [
            "Why do many workers struggle to find a good work-life balance?",
            "Do you think flexible working hours help people perform better?",
            "How can companies reduce stress for their employees?",
            "Will automation make people's working weeks shorter in the future?",
        ],
    },
    {
        "id": "mock-home-living",
        "title": "Home & Neighbourhood",
        "camRef": "Cam 16 Style",
        "part1": [
            "Do you live in a house or an apartment?",
            "Which room in your home is your favourite?",
            "Do you know many of your neighbours?",
            "What kind of home would you like to live in in the future?",
        ],
        "part2": {
            "prompt": "Describe a place in your home where you like to relax.",
            "bullets": [
                "Where it is in your home",
                "What it looks like",
                "What you usually do there",
                "And explain why you feel relaxed in this space.",
            ],
        },
        "part3": [
            "What are the main differences between living in a house and an apartment?",
            "Why do people in big cities often know fewer neighbours than in the past?",
            "How can cities make housing more affordable for young people?",
            "Do you think smart homes will become normal in ten years?",
        ],
    },
    {
        "id": "mock-shopping",
        "title": "Shopping & Local Shops",
        "camRef": "Cam 19 Style",
        "part1": [
            "Do you enjoy going shopping?",
            "Do you prefer shopping online or in local shops?",
            "What was the last thing you bought for yourself?",
            "Do you usually compare prices before buying something?",
        ],
        "part2": {
            "prompt": "Describe a local shop or market that you often visit.",
            "bullets": [
                "Where it is",
                "What kinds of things it sells",
                "How often you go there",
                "And explain why you prefer it to other places.",
            ],
        },
        "part3": [
            "Why are many small local shops closing in big cities?",
            "What are the disadvantages of shopping online?",
            "Should shoppers try to buy more local products?",
            "How has advertising influenced what young people buy?",
        ],
    },
    {
        "id": "mock-travel",
        "title": "A Memorable Journey",
        "camRef": "Cam 15 Style",
        "part1": [
            "Do you like travelling to new places?",
            "How do you usually travel when you go on holiday?",
            "What kind of weather do you prefer for a trip?",
            "Do you like taking photos when you travel?",
        ],
        "part2": {
            "prompt": "Describe a memorable trip you took with your family or friends.",
            "bullets": [
                "Where you went and when",
                "Who you travelled with",
                "What activities you did there",
                "And explain why you still remember this trip.",
            ],
        },
        "part3": [
            "Why do people enjoy travelling to places with a very different culture?",
            "How can tourism help a local area financially?",
            "What problems can too many tourists cause?",
            "Do you think space tourism will ever be common?",
        ],
    },
    {
        "id": "mock-reading-books",
        "title": "Reading & Stories",
        "camRef": "Cam 17 Style",
        "part1": [
            "Do you read books very often?",
            "What kind of books did you like reading as a child?",
            "Do you prefer reading on paper or on a screen?",
            "Have you ever read a book more than once?",
        ],
        "part2": {
            "prompt": "Describe a book or article that taught you something interesting.",
            "bullets": [
                "What it was about",
                "When and where you read it",
                "What you learned from it",
                "And explain why you would recommend it to others.",
            ],
        },
        "part3": [
            "Why do some young people prefer short videos over reading books?",
            "How can parents encourage their children to read more?",
            "Will public libraries still be important in the digital age?",
            "Do you think reading fiction helps people understand others better?",
        ],
    },
    {
        "id": "mock-transport",
        "title": "Transport & Getting Around",
        "camRef": "Cam 18 Style",
        "part1": [
            "What is the most common way to travel in your hometown?",
            "Do you often use public transport?",
            "What do you dislike about traffic during rush hour?",
            "Do you like walking to places if they are close?",
        ],
        "part2": {
            "prompt": "Describe a journey by public transport that you remember well.",
            "bullets": [
                "Where you were going",
                "What type of transport you used",
                "What happened during the journey",
                "And explain how you felt about it.",
            ],
        },
        "part3": [
            "How can cities persuade more people to use buses or trains?",
            "Are electric vehicles a good solution to air pollution?",
            "Why do people still prefer owning a private car or motorbike?",
            "How might city transport look in 30 years?",
        ],
    },
    {
        "id": "mock-friends",
        "title": "Friendship & Helping Others",
        "camRef": "Cam 16 Style",
        "part1": [
            "Do you have a lot of close friends or just a few?",
            "What do you usually do when you meet your friends?",
            "How long have you known your best friend?",
            "Is it easy to make new friends as an adult?",
        ],
        "part2": {
            "prompt": "Describe a friend who gave you good advice when you needed it.",
            "bullets": [
                "Who this friend is",
                "What problem you had at that time",
                "What advice they gave you",
                "And explain how that advice helped you.",
            ],
        },
        "part3": [
            "What qualities make someone a truly good friend?",
            "Why do some people prefer asking friends for advice instead of family?",
            "Has social media made friendships stronger or weaker?",
            "Do you think older people make friends differently from teenagers?",
        ],
    },
    {
        "id": "mock-environment",
        "title": "Environment & Recycling",
        "camRef": "Cam 19 Style",
        "part1": [
            "Do you try to recycle things at home?",
            "Are there enough recycling bins in your neighbourhood?",
            "Did you learn about protecting nature at school?",
            "What small thing do you do to save energy?",
        ],
        "part2": {
            "prompt": "Describe an environmental habit that you or your family started recently.",
            "bullets": [
                "What the habit is",
                "When you started doing it",
                "Whether it was easy or difficult to keep",
                "And explain why you think it is important.",
            ],
        },
        "part3": [
            "Why do many people still use single-use plastic every day?",
            "Who should take more responsibility for pollution: governments or individuals?",
            "How can schools make environmental lessons more practical?",
            "Do you think businesses will become greener over the next decade?",
        ],
    },
    {
        "id": "mock-celebrations",
        "title": "Special Events & Celebrations",
        "camRef": "Cam 15 Style",
        "part1": [
            "What is the most important festival in your country?",
            "Do you like big parties or small gatherings?",
            "What do people usually eat during holidays?",
            "Did you celebrate your last birthday with family?",
        ],
        "part2": {
            "prompt": "Describe a family celebration or event that you really enjoyed.",
            "bullets": [
                "What the event was",
                "Where it took place",
                "Who attended and what you did",
                "And explain why it was so special to you.",
            ],
        },
        "part3": [
            "Why are traditional festivals still important to modern society?",
            "Do young people celebrate holidays differently from their grandparents?",
            "Do people spend too much money on weddings and parties today?",
            "How do public events help bring a community together?",
        ],
    },
]


def get_bank():
    return {
        "warmup": WARMUP_TOPICS,
        "tense": TENSE_DRILLS,
        "mock": MOCK_SETS,
    }
