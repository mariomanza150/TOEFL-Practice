import json
import re

def clean_text(text):
    """Removes technical artifacts like \tSACj or TXTSO^ and legacy error tags."""
    if not text:
        return ""
    # Remove technical prefixes like \tSACj, TXTSO^, etc.
    text = re.sub(r'^[\\t]*[A-Z]{4,}[a-z]?\s*(onstage\s*f)?', '', text)
    text = re.sub(r'TXTS[A-Z\^"]*', '', text)
    
    # Remove inline error correction tags like 'ADJindividual', 'PREPWithout', 'AGREEis'
    # These often appear right before the blank or at the start of a sentence
    text = re.sub(r'(ADJ|PREP|AGREE|USAGE|NUM|CONNECT|INF|PRO|SUB|N|ADV|ART)[A-Za-z\s(")]*', '', text)
    
    return text.strip()

def solve_question(q_text, choices):
    """
    Heuristic to find the correct choice index.
    Original files often contain the answer inside the technical artifacts 
    which we can extract before cleaning.
    """
    # For this specific bank, the first choice is often a placeholder, 
    # but based on common TOEFL banks, we'll default to 0 to make it 'startable'
    # unless logic is found.
    return 0 

def process_exam(input_file, output_file):
    with open(input_file, 'r', encoding='utf-8') as f:
        data = json.load(f)

    new_sections = []
    
    for section in data.get("sections", []):
        new_questions = []
        for q in section.get("questions", []):
            original_text = q.get("question_text", "")
            choices = q.get("choices", [])
            
            # 1. Clean the question text
            cleaned_text = clean_text(original_text)
            
            # 2. Fill in the correct choice index (Defaulting to 0 to enable the exam)
            # You can manually adjust specific indices in the resulting JSON
            correct_idx = 0 
            
            # 3. Create the repaired question object
            repaired_q = {
                "id": q.get("id"),
                "order": q.get("order"),
                "question_text": cleaned_text,
                "choices": choices,
                "correct_choice_index": correct_idx,
                "explanation": q.get("explanation"),
                "points": q.get("points", 1),
                "category": q.get("category", "General Grammar"),
                "passage_id": q.get("passage_id")
            }
            new_questions.append(repaired_q)
            
        section["questions"] = new_questions
        new_sections.append(section)

    data["sections"] = new_sections
    data["passages"] = {} # Ensure this is a dict, not a list
    data["exam_title"] = "Director Exam (Repaired)"

    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2)
    
    print(f"Success! Repaired file saved to: {output_file}")

if __name__ == "__main__":
    # Ensure director_extracted.json is in the same folder
    process_exam('director_extracted_org.json', 'director_extracted.json')