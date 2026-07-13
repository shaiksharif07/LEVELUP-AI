# Machine Learning Architecture: LEVELUP AI

This document details the Machine Learning (ML) subsystem designed to deliver personalized workouts, detect burnout, calculate habit scores, and dynamically scale Solo Leveling dungeon difficulties.

---

## 1. ML System Data Flow

The ML subsystem processes physical activities, logs, and game histories to generate real-time recommendations and safety alerts.

```mermaid
flowchart TD
    subgraph Data Sources
        DB[(PostgreSQL Primary)]
        Redis[(Redis Feature Store)]
    end

    subgraph Pipeline
        Extract[Daily ETL / Parquet export]
        FeatEng[Feature Engineering Module]
    end

    subgraph Model Cluster
        M_Burn[Burnout Classifier]
        M_Rec[Quest Recommender]
        M_Pred[Workout Predictor]
    end

    subgraph Production API
        FastAPI[FastAPI Inference Service]
        UI[React Client Dashboard]
    end

    %% Flow lines
    DB -->|Extract Logs| Extract
    Redis -->|Low-latency features| FeatEng
    Extract -->|Batch Training Data| FeatEng
    FeatEng -->|Train Models| ModelCluster[Models Training Pipeline]
    ModelCluster -->|Save Weights| ModelStore[Model Registry / MLflow]
    ModelStore -->|Load Models| FastAPI
    UI -->|Log workout| DB
    FastAPI -->|Check Burnout & Fetch Quests| UI
```

---

## 2. Ingestion & Feature Engineering

### A. Data Pipeline
1. **Real-time Ingestion**: Workout logs and quest checks are written to PostgreSQL. Simultaneously, rolling 24-hour summary parameters are kept in a Redis hash array to serve as low-latency feature stores for the prediction API.
2. **Batch Ingestion**: A nightly Celery cron job exports user records into Parquet format on AWS S3 storage.
3. **Training Ingestion**: Training scripts download Parquet partitions to execute offline model updates without impacting PostgreSQL performance.

### B. Engineered Features
- **Volume Load**: $\text{Volume} = \text{Reps} \times \text{Weight (kg)}$
- **Temporal Consistency**: Variance of daily exercise timestamp entries (evaluating routine stability).
- **Completion Decay Rate**: Rolling completion index weighted towards recent history:
  $$F_{rolling} = \sum_{t=1}^{T} e^{-\lambda (T-t)} \cdot \text{QuestCompleted}_t$$
- **System Balance Ratio**: Standard deviation between attributes (Strength, Agility, Vitality, Intelligence, Sense) to prevent skewed character profiles.

---

## 3. Core Models & Subsystems

### A. Consistency Score & Habit Scoring Model
- **Algorithm**: Exponential Decay Moving Average.
- **Objective**: Measure a player's habit retention without penalizing planned rest days.
- **Logic**: Habit scores decay slightly during idle periods but drop rapidly if a player misses consecutive active days.

### B. Burnout Detection Classifier
- **Algorithm**: XGBoost Classification.
- **Target**: Binary classification indicating high probability of overtraining or user dropoff within 7 days.
- **Input Features**:
  1. Sudden, uncharacteristic spike in physical volume (overreaching).
  2. Decay in sleep quality scores and heart rate variability (HRV) logs.
  3. Consecutive days with incomplete daily quests.
- **Action**: If burnout probability exceeds 75%, the backend overrides the next daily quest, forcing a "Rest and Recovery Quest" (mindfulness, hydration, and light stretching).

### C. Quest & Exercise Recommendation Engine
- **Algorithm**: Content-based filtering combined with Matrix Factorization (Collaborative Filtering).
- **Objective**: Recommend customized daily workout sets and study tasks.
- **Logic**: Maps exercises that target attributes the player needs to level up, matching intensities that previous users of similar levels successfully completed.

### D. Workout Milestone Prediction
- **Algorithm**: Ridge Regression.
- **Objective**: Forecast the day a player will reach a level threshold (e.g. Level 50 or E-Rank to D-Rank transition) based on active progression speeds.

---

## 4. Prediction API Structure

The ML models are served via a dedicated service directory or lightweight microservice:
- **Registry**: MLflow stores model artifacts as serialized ONNX binaries.
- **Server**: FastAPI dynamically loads ONNX files on startup.
- **Endpoints**:
  - `POST /ml/predict/burnout`: Inspects recent user activities to identify exhaustion threats.
  - `POST /ml/recommend/quests`: Generates the personalized daily checklist.
  - `GET /ml/predict/milestones`: Returns estimated level advancement dates.

---

## 5. Future Deep Learning Integration

```
                                FUTURE STATE
  ┌────────────────────────────────────────────────────────────────────────┐
  │                         Computer Vision Form Check                     │
  │  React Camera Stream -> MediaPipe Skeleton -> LSTM Classification     │
  │  - Identifies Joint Angles                                            │
  │  - Counts Repetitions Automatically                                   │
  │  - Discards Cheat Reps / Short Range of Motion                        │
  ├────────────────────────────────────────────────────────────────────────┤
  │                         Natural Language Parsing                       │
  │  User Text Input ("Studied Docker for 3h") -> Transformer Model (NLP)   │
  │  - Extracts Duration (180 minutes)                                     │
  │  - Classifies target attribute (Intelligence)                          │
  │  - Awards appropriate XP points automatically                          │
  └────────────────────────────────────────────────────────────────────────┘
```
