# How I Used AI Tools

### Tools I Used
- **Claude Code (VS Code):** Used it as my main coding assistant to build and implement the project.
- **Claude (Chat):** Used it to understand the project brief, plan the architecture, think through the approach, and prepare prompts for Claude Code.

### What I Did Myself

I was involved throughout the project, from choosing the use case to reviewing the implementation and testing the final result.

- I chose **UC1 (Invoice Exception Desk)** because the rules were clear (Pay / Hold / Escalate), and different invoices required different types of checks.
- I personally set up the development environment, installed Python and Git, configured my Groq and Gemini API keys, and resolved an antivirus issue that was quarantining Python's OpenSSL files.
- I reviewed Claude's initial implementation plan and suggested several important changes. I wanted each specialist to interpret its findings rather than simply pass numbers around, every safety-net intervention to be logged, expected answers to be defined from the policy before testing, and email content like "mark it paid" to be treated as data rather than an instruction.
- I reviewed the generated code and checked how the different components worked together.
- I also ran the project, checked the evaluation results, reviewed failures and verified that the expected answers were not modified just to improve the score.

### What Claude Code Did

Claude Code handled most of the actual code generation and implementation. It:

- Read the project pack and created `docs/rules_found.md` containing the extracted business rules.
- Implemented the tools, orchestrator, specialist agents, validation, retry logic and logging.
- Implemented result storage in `mock_system/`, along with the `run` and `eval` commands.
- Created the tests and documentation.
- Identified and fixed two failures during the initial run, both caused by fallback text that didn't match its own schema.

### My Honest Assessment of the Result

The final evaluation score was **10/10**. However, I want to be clear about what that means: Python handles the actual business-rule decisions, so the score mainly validates the rules and workflow rather than proving that the AI models make correct decisions independently.

The models are responsible for selecting specialists and generating explanations, while Python ensures the final decisions follow the defined policy.

I also initially ran into Groq's free daily usage limit with the larger model, so I switched to a smaller model for the final evaluation.

### Recording Note

My initial sessions weren't recorded because Git Bash wasn't installed on my laptop, and the recording hook depended on it. I installed Git Bash, restarted my setup, and recording worked correctly afterwards.