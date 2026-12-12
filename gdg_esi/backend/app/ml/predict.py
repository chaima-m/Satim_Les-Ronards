from app.ml.model_loader import load_model


def predict(features):
    model = load_model()
    if model is None:
        return None
    return model.predict(features)
