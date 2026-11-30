"""Recall Radar: how likely is a car to get a new recall in the next 12 months?

Modules, in the order the pipeline runs them:

    src.ml.data      read the cleaned CSVs and link recalls and complaints to cars
    src.ml.features  build one row per car per quarter (features + label)
    src.ml.train     compare baselines and models on a time split, save the model
    src.ml.score     score every car as of the latest data date

See docs/recall_radar_model_card.md for what the model does and its limits.
"""
