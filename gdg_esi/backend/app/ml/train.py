"""Fit the project forecasting estimator and persist a reusable artifact."""

def train(rows, labels, output_path="artifacts/forecast_model.joblib"):
    from pathlib import Path
    import joblib
    from sklearn.ensemble import HistGradientBoostingRegressor
    model = HistGradientBoostingRegressor(max_iter=100, max_leaf_nodes=15, learning_rate=.08,
        l2_regularization=2.0, random_state=42)
    model.fit(rows, labels)
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, target)
    return model
