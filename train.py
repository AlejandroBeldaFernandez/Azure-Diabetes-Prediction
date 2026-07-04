import numpy as np
import random
from sklearn.datasets import load_diabetes
from sklearn.ensemble import RandomForestRegressor
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.model_selection import train_test_split
from sklearn.metrics import root_mean_squared_error, r2_score
import joblib

SEED = 123
random.seed(SEED)
np.random.seed(SEED)

data = load_diabetes()
X, y = data.data, data.target

X_train, X_test, y_train, y_test = train_test_split(
    X, y, test_size=0.2, random_state=SEED
)

pipeline = Pipeline([
    ('scaler', StandardScaler()),
    ('reg', RandomForestRegressor(random_state=SEED, n_estimators=100, max_depth=5))
])
pipeline.fit(X_train, y_train)

y_pred = pipeline.predict(X_test)
print(f"RMSE: {root_mean_squared_error(y_test, y_pred):.2f}")
print(f"R2: {r2_score(y_test, y_pred):.3f}")

joblib.dump(pipeline, "pipeline_diabetes.pkl")
print("Model saved as pipeline_diabetes.pkl")