# Sample Data Directory

This directory contains lightweight, self-contained sample files used for testing, benchmarking, and live demonstrations of AutoPilot's file-processing and memory tools.

## Files

| File | Description | Primary Tools Exercised |
| :--- | :--- | :--- |
| `sample.csv` | 20-row tabular dataset with columns `name`, `age`, `city`, `score`, `category` | `file_read`, `csv_write`, `excel_write`, `excel_read` |
| `sample.txt` | Three-paragraph essay on offline-first AI automation and ReAct tool-calling | `file_read`, `file_write`, `docx_write`, `answer_question` |

## Usage Examples

- **Read CSV & Export to Excel (Viva Demo):**
  Ask AutoPilot in Chat:
  > *"Read `sample_data/sample.csv`, compute the average score by category, and write the summary to `sandbox/category_scores.xlsx`."*
- **Summarize Text & Draft Document:**
  Ask AutoPilot in Chat:
  > *"Read `sample_data/sample.txt` and save a bulleted summary to `sandbox/summary.docx`."*

All relative paths in file tools resolve against `backend/sandbox/`, while `backend/sample_data/` is explicitly included in the path sandbox's allowed roots for safe read access.
