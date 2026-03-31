import pandas as pd
from sklearn.linear_model import LogisticRegression
import joblib
from sentence_transformers import SentenceTransformer

# Load dataset
df = pd.read_csv("intent_dataset.csv")  # text,intent
modelpath=r"/home/raspi/.cache/huggingface/hub/models--sentence-transformers--paraphrase-multilingual-MiniLM-L12-v2/snapshots/e8f8c211226b894fcb81acc59f3b34ba3efd5f42"

# Load sentence transformer
model = SentenceTransformer(
    modelpath,
    local_files_only=True
)


# Encode text into embeddings
X = model.encode(df["text"].tolist())
y = df["intent"].tolist()

# Train classifier
clf = LogisticRegression(max_iter=1000)
clf.fit(X, y)

# Save classifier
joblib.dump(clf, "./models/intent_model.pkl")
print("✅ Model trained and saved as models/intent_model.pkl")
