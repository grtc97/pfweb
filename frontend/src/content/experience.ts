/**
 * Everything on the Experience page, in display order: main roles, earlier
 * roles, skill groups, education and honors. Edit here; the page layout is in
 * pages/ExperiencePage.tsx. Write years as "2021 – 2022" (en dash with spaces);
 * content.test.ts checks the format and catches empty fields.
 */

import type { EducationItem, ExperienceItem, SkillGroup } from '../types/portfolio'

/** Main roles, newest first. */
export const EXPERIENCE: ExperienceItem[] = [
    {
        company: 'Freelancer',
        role: 'AI Engineer',
        duration: '2022 – 2026',
        location: 'Pune, India',
        highlights: [
            'Built a finance chatbot that reduced LLM token cost by 70%, by implementing zero token architecture.',
            'Built a multi-agent legal RAG system with MCP, Qdrant and LangChain; its verifier reached 99% accuracy on 4000+ quote checks.',
            'Built and deployed RAG chatbots for Law and EdTech on GCP, using fine-tuned Llama and OpenAI GPT models.',
        ],
    },
    {
        company: 'JetSynthesys',
        role: 'Data Scientist',
        duration: '2021 – 2022',
        location: 'Pune, India',
        highlights: [
            'Led data science for Wakau, a short-video social platform; built and deployed models to analyze video, image, audio, text and interaction data.',
            'Developed a recommendation engine that raised overall user engagement by 74%.',
            'Automated content moderation and labeling with Inception V3 and YOLO transfer-learning models, cutting content-management cost by 60%.',
            'Implemented feature engineering, user and content segmentation, and A/B testing for product analysis.',
            'Built an AI caller-tune (CRBT) system for Airtel-Wynk songs; proposed the project and won the work order.',
            'Amazon AI Awards 2021: the JetSynthesys (Wakau) team won Best B2C Innovation leveraging Amazon AI/ML Services (startup segment). Developed prototypes using AWS services for Wakau and optimized their cost.',
        ],
    },
]

/** Older roles, shown compactly under "Earlier roles", newest first. */
export const EARLIER_EXPERIENCE: ExperienceItem[] = [
    {
        company: 'Arizona State University',
        role: 'Ph.D. Student (Discontinued), Computer Science',
        duration: '2017 – 2019',
        location: 'Tempe, AZ, USA',
        highlights: [
            'Worked on social media mining, NLP and bioinformatics projects.',
            'Worked as a Graduate Teaching Associate for undergraduate programming courses for one year.',
        ],
    },
    {
        company: 'University of Minnesota, Twin Cities',
        role: 'Data Science Developer / Researcher',
        duration: '2015 – 2016',
        location: 'Minneapolis, MN, USA',
        highlights: [
            'Developed ML-based computational models to analyze decision-making, learning and emotion control from behavioral data.',
            'Developed predictive models based on Logistic Regression, Random Forest, Drift Diffusion Model and Bayesian Survival Analysis.',
        ],
    },
    {
        company: 'Indian Institute of Technology Bombay',
        role: 'Software Development Research Assistant',
        duration: '2012 – 2013',
        location: 'Mumbai, India',
        highlights: [
            'Developed educational tools based on Python, Scilab and GNU Radio.',
            'Developed an embedded system platform for a low-cost tablet.',
        ],
    },
]

/** Skills, shown as labelled rows of tags. */
export const SKILL_GROUPS: SkillGroup[] = [
    {
        name: 'Generative AI & LLM',
        skills: [
            'Chatbots',
            'LangChain',
            'RAG',
            'Agentic Automation',
            'Agent Harness',
            'MCP',
            'LLM Fine-tuning',
            'PEFT/LoRA',
            'Quantization',
            'LLM Evaluation',
            'RAGAS',
            'Langfuse',
            'LLM Cost Optimization',
            'Zero Token Architecture',
            'Context Engineering',
            'Llama',
            'OpenAI GPT',
        ],
    },
    {
        name: 'Data Science & ML',
        skills: [
            'Machine Learning',
            'Deep Learning',
            'Predictive Models',
            'Computer Vision',
            'Recommendation Systems',
            'scikit-learn',
            'pandas',
            'OpenCV',
            'Transformers',
        ],
    },
    {
        name: 'Software Engineering & Cloud',
        skills: ['Python', 'FastAPI', 'Pydantic', 'pytest', 'AWS', 'GCP', 'Docker', 'Git', 'Qdrant', 'OpenTelemetry'],
    },
]

export const EDUCATION: EducationItem[] = [
    {
        institution: 'University of Minnesota, Twin Cities',
        degree: 'M.S., Computer Science',
        years: '2013 – 2015',
    },
    {
        institution: 'Vishwakarma Institute of Technology (SPPU), Pune',
        degree: 'B.E., Instrumentation and Control Engineering',
        years: '2008 – 2012',
    },
]

export const HONORS: string[] = [
    'Winner: Paytm Build for India AI Hackathon - Mumbai 2026',
    'Amazon AI Awards 2021: Best B2C Innovation leveraging Amazon AI/ML Services (startup segment), won by the JetSynthesys (Wakau) team.',
]
