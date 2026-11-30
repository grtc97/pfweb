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
        role: 'Independent AI Engineer & Data Scientist',
        duration: '2022 – 2025',
        location: 'Pune, India',
        highlights: [
            'Developed LLM-based chatbots and RAG systems with vector search over private knowledge bases for enterprise clients, using PEFT/LoRA fine-tuning and model quantization.',
            'Built and deployed AI agents and agentic workflows that automate multi-step business processes.',
            'Created domain-specific evaluation datasets and measured the performance of agentic systems.',
        ],
    },
    {
        company: 'JetSynthesys',
        role: 'Data Scientist',
        duration: '2021 – 2022',
        location: 'Pune, India',
        highlights: [
            'Built the recommendation system for Wakau, a short-video social platform, from video, image, audio, text and interaction data.',
            'Built and deployed multiple data science models to production on AWS.',
            'Performed feature engineering and customer segmentation, and led product analysis and business development initiatives.',
            'Amazon AI Awards 2021: the JetSynthesys (Wakau) team won Best B2C Innovation leveraging Amazon AI/ML Services (startup segment).',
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
        highlights: ['Worked on NLP and social media mining projects.', 'Analysed bioinformatics datasets.'],
    },
    {
        company: 'University of Minnesota, Twin Cities',
        role: 'Data Science Developer / Researcher',
        duration: '2015 – 2016',
        location: 'Minneapolis, MN, USA',
        highlights: [
            'Designed machine learning and deep learning models for behavioural analysis and decision-making prediction.',
        ],
    },
    {
        company: 'Indian Institute of Technology Bombay',
        role: 'Software Development Research Assistant',
        duration: '2012 – 2013',
        location: 'Mumbai, India',
        highlights: ['Developed Python-based educational tools and a low-cost embedded system platform.'],
    },
]

/** Skills, shown as labelled rows of tags. */
export const SKILL_GROUPS: SkillGroup[] = [
    {
        name: 'Generative AI',
        skills: ['RAG', 'AI Agents', 'Agentic Automation', 'LLM Finetuning', 'MCP'],
    },
    {
        name: 'Data Science & ML',
        skills: ['Machine Learning', 'Deep Learning', 'NLP', 'Recommendation Systems'],
    },
    {
        name: 'Software Engineering & Cloud',
        skills: ['Python', 'FastAPI', 'AWS', 'GCP', 'Docker', 'Git'],
    },
]

export const EDUCATION: EducationItem[] = [
    {
        institution: 'University of Minnesota, Twin Cities',
        degree: 'M.S., Computer Science',
        years: '2013 – 2015',
    },
    {
        institution: 'Vishwakarma Institute of Technology, Pune',
        degree: 'B.Tech., Instrumentation and Control Engineering',
        years: '2008 – 2012',
    },
]

export const HONORS: string[] = [
    'Winner: Paytm Build for India AI Hackathon - Mumbai 2026',
    'Amazon AI Awards 2021: Best B2C Innovation leveraging Amazon AI/ML Services (startup segment), won by the JetSynthesys (Wakau) team.',
]
