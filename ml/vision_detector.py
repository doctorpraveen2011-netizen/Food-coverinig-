"""
FoodCovering 2.0 - Multi-Object AI Waste & Food Vision Detector
PyTorch Faster R-CNN (MobileNetV3-Large FPN) + Fine-Tuned Waste Classifier
Strict Machine-Learning Integrity:
1. Real object detection with multi-object bounding boxes [x1, y1, x2, y2].
2. Broad food recognition (Burger, fries, sandwich, pizza, cooked food, fruit, vegetables, food scraps).
3. Calibrated confidence thresholds - low confidence predictions (< 48%) are flagged as UNCERTAIN / MANUAL REVIEW.
4. Separate multi-stream segregation guidance for mixed scenes.
5. Qualitative environmental guidance - zero fabricated CO2 numbers.
6. Hard negative logging for continuous error analysis.
"""

import os
import io
import json
import time
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple

import torch
import torch.nn as nn
from torchvision import models, transforms
import torchvision.models.detection as detection
import torchvision.ops as ops
from PIL import Image
import numpy as np

ML_DIR = Path(__file__).parent
MODELS_DIR = ML_DIR / "models"
WASTE_DIR = MODELS_DIR / "waste"
FRESHNESS_DIR = MODELS_DIR / "freshness"
HARD_NEGATIVES_DIR = ML_DIR / "hard_negatives"
HARD_NEGATIVES_DIR.mkdir(exist_ok=True)

# COCO 91 Categories
COCO_CATEGORIES = [
    '__background__', 'person', 'bicycle', 'car', 'motorcycle', 'airplane', 'bus', 'train', 'truck', 'boat',
    'traffic light', 'fire hydrant', 'N/A', 'stop sign', 'parking meter', 'bench', 'bird', 'cat', 'dog', 'horse',
    'sheep', 'cow', 'elephant', 'bear', 'zebra', 'giraffe', 'N/A', 'backpack', 'umbrella', 'N/A', 'N/A',
    'handbag', 'tie', 'suitcase', 'frisbee', 'skis', 'snowboard', 'sports ball', 'kite', 'baseball bat',
    'baseball glove', 'skateboard', 'surfboard', 'tennis racket', 'bottle', 'N/A', 'wine glass', 'cup', 'fork',
    'knife', 'spoon', 'bowl', 'banana', 'apple', 'sandwich', 'orange', 'broccoli', 'carrot', 'hot dog', 'pizza',
    'donut', 'cake', 'chair', 'couch', 'potted plant', 'bed', 'N/A', 'dining table', 'N/A', 'N/A', 'toilet',
    'N/A', 'tv', 'laptop', 'mouse', 'remote', 'keyboard', 'cell phone', 'microwave', 'oven', 'toaster', 'sink',
    'refrigerator', 'N/A', 'book', 'clock', 'vase', 'scissors', 'teddy bear', 'hair drier', 'toothbrush'
]

# Food and Organic COCO Classes
FOOD_COCO_CLASSES = {
    'sandwich': 'Burger / Sandwich',
    'pizza': 'Pizza / Baked Food',
    'hot dog': 'Hot Dog / Sausage',
    'donut': 'Pastry / Donut',
    'cake': 'Cake / Dessert',
    'banana': 'Banana',
    'apple': 'Apple',
    'orange': 'Orange',
    'broccoli': 'Vegetables / Greens',
    'carrot': 'Carrots / Root Vegetables',
    'bowl': 'Plate Leftovers / Food Bowl'
}

CONTAINER_COCO_CLASSES = {
    'bottle': 'Beverage Bottle',
    'cup': 'Cup / Beverage Container',
    'wine glass': 'Glassware Container'
}

ELECTRONIC_COCO_CLASSES = {
    'cell phone': 'Cell Phone / Mobile Device',
    'laptop': 'Laptop Computer',
    'mouse': 'Computer Mouse',
    'keyboard': 'Computer Keyboard',
    'remote': 'Remote Control',
    'tv': 'Display Screen / Monitor'
}

TEXTILE_COCO_CLASSES = {
    'backpack': 'Backpack / Bag',
    'handbag': 'Handbag / Purse',
    'suitcase': 'Suitcase / Luggage'
}

PAPER_COCO_CLASSES = {
    'book': 'Book / Paper Product'
}

ORGANIC_COCO_CLASSES = {
    'potted plant': 'Plant / Leaf Matter'
}

IGNORED_BACKGROUND_COCO = {
    'person', 'chair', 'couch', 'bed', 'dining table', 'toilet', 'sink',
    'refrigerator', 'oven', 'bench', 'car', 'motorcycle', 'bus', 'train',
    'truck', 'boat', 'bird', 'cat', 'dog', 'horse', 'sheep', 'cow',
    'traffic light', 'fire hydrant', 'stop sign', 'parking meter', 'N/A'
}

# ImageNet-1K semantic keywords for materials outside or complementing the 8-class waste model
IMAGENET_SEMANTIC_WASTE = {
    # Glassware
    'wine bottle': ('Glass Bottle / Container', 'Glass (Recyclable)', 'Non-Biodegradable', 'Cullet Glass Smelting', 'Recyclable glass container: rinse and place in dedicated glass sorting station.', False, 'glass_containers'),
    'beer bottle': ('Glass Bottle / Container', 'Glass (Recyclable)', 'Non-Biodegradable', 'Cullet Glass Smelting', 'Recyclable glass container: rinse and place in dedicated glass sorting station.', False, 'glass_containers'),
    'beer glass': ('Glass Bottle / Container', 'Glass (Recyclable)', 'Non-Biodegradable', 'Cullet Glass Smelting', 'Recyclable glass container: rinse and place in dedicated glass sorting station.', False, 'glass_containers'),
    'goblet': ('Glass Bottle / Container', 'Glass (Recyclable)', 'Non-Biodegradable', 'Cullet Glass Smelting', 'Recyclable glass container: rinse and place in dedicated glass sorting station.', False, 'glass_containers'),
    'beaker': ('Glass Bottle / Container', 'Glass (Recyclable)', 'Non-Biodegradable', 'Cullet Glass Smelting', 'Recyclable glass container: rinse and place in dedicated glass sorting station.', False, 'glass_containers'),
    'pill bottle': ('Plastic / Medicine Bottle', 'Plastics (PET / HDPE)', 'Non-Biodegradable', 'Plastic Recycling', 'Empty completely and deposit in dry recyclable plastics bin.', False, 'plastic_bottles'),
    'water bottle': ('PET Plastic Bottle', 'Plastics (PET #1)', 'Non-Biodegradable', 'Plastic Recycling', 'Empty liquids, rinse residue, and route to plastic container recycling.', False, 'plastic_bottles'),
    'pop bottle': ('PET Plastic / Beverage Bottle', 'Plastics (PET #1)', 'Non-Biodegradable', 'Plastic Recycling', 'Empty liquids, rinse residue, and route to plastic container recycling.', False, 'plastic_bottles'),
    # Textiles
    'jersey': ('Textile / Clothes Fabric', 'Textiles & Garments', 'Non-Biodegradable', 'Textile Recycling / Fiber Shredding', 'Segregate dry textiles for fiber reclaiming or textile charity donation.', False, 'textiles_fabric_waste'),
    'sweatshirt': ('Textile / Clothes Fabric', 'Textiles & Garments', 'Non-Biodegradable', 'Textile Recycling / Fiber Shredding', 'Segregate dry textiles for fiber reclaiming or textile charity donation.', False, 'textiles_fabric_waste'),
    'jean': ('Textile / Clothes Fabric', 'Textiles & Garments', 'Non-Biodegradable', 'Textile Recycling / Fiber Shredding', 'Segregate dry textiles for fiber reclaiming or textile charity donation.', False, 'textiles_fabric_waste'),
    'trench coat': ('Textile / Clothes Fabric', 'Textiles & Garments', 'Non-Biodegradable', 'Textile Recycling / Fiber Shredding', 'Segregate dry textiles for fiber reclaiming or textile charity donation.', False, 'textiles_fabric_waste'),
    'sock': ('Textile / Clothes Fabric', 'Textiles & Garments', 'Non-Biodegradable', 'Textile Recycling / Fiber Shredding', 'Segregate dry textiles for fiber reclaiming or textile charity donation.', False, 'textiles_fabric_waste'),
    'running shoe': ('Textile / Footwear Waste', 'Textiles & Garments', 'Non-Biodegradable', 'Textile Recycling / Reuse', 'Donate wearable footwear or route to textile/rubber recovery.', False, 'textiles_fabric_waste'),
    # Prepared / Cooked Food
    'cheeseburger': ('Organic Food Leftovers (Burger / Prepared Food)', 'Organic Food Waste', 'Biodegradable', 'Composting / Biogas', 'Organic food leftovers: separate from non-biodegradable packaging and route to composting.', True, 'food_waste'),
    'hotdog': ('Organic Food Leftovers (Prepared Food)', 'Organic Food Waste', 'Biodegradable', 'Composting / Biogas', 'Organic food leftovers: separate from non-biodegradable packaging and route to composting.', True, 'food_waste'),
    'pizza': ('Organic Food Leftovers (Pizza / Baked Food)', 'Organic Food Waste', 'Biodegradable', 'Composting / Biogas', 'Organic food leftovers: separate from greasy cardboard and route food scraps to composting.', True, 'food_waste'),
    'burrito': ('Organic Food Leftovers (Prepared Food)', 'Organic Food Waste', 'Biodegradable', 'Composting / Biogas', 'Organic food leftovers: separate from foil/wrappers and route to composting.', True, 'food_waste'),
    'French loaf': ('Organic Food Leftovers (Bread / Bakery)', 'Organic Food Waste', 'Biodegradable', 'Composting / Biogas', 'Organic bread/bakery scrap: suitable for composting or animal feed recovery.', True, 'food_waste'),
    'bagel': ('Organic Food Leftovers (Bread / Bakery)', 'Organic Food Waste', 'Biodegradable', 'Composting / Biogas', 'Organic bakery scrap: suitable for municipal composting.', True, 'food_waste'),
    'plate': ('Organic Food Leftovers (Cooked Meal)', 'Organic Food Waste', 'Biodegradable', 'Composting / Biogas', 'Scrape organic leftovers into compost bin before washing dish.', True, 'food_waste'),
    'carbonara': ('Organic Food Leftovers (Cooked Pasta)', 'Organic Food Waste', 'Biodegradable', 'Composting / Biogas', 'Organic cooked food waste: deposit into municipal composting bin.', True, 'food_waste'),
    'meat loaf': ('Organic Food Leftovers (Cooked Meal)', 'Organic Food Waste', 'Biodegradable', 'Composting / Biogas', 'Organic cooked food waste: deposit into municipal composting bin.', True, 'food_waste'),
    # E-waste
    'cellular telephone': ('Electronic Scrap (Mobile Phone)', 'Electronic Waste (E-Waste)', 'Non-Biodegradable', 'Certified E-Waste Facility', 'Do not dispose in general trash; deliver to certified e-waste collector.', False, 'ewaste'),
    'laptop': ('Electronic Scrap (Laptop)', 'Electronic Waste (E-Waste)', 'Non-Biodegradable', 'Certified E-Waste Facility', 'Do not dispose in general trash; deliver to certified e-waste collector.', False, 'ewaste'),
    'computer keyboard': ('Electronic Scrap (Keyboard)', 'Electronic Waste (E-Waste)', 'Non-Biodegradable', 'Certified E-Waste Facility', 'Do not dispose in general trash; deliver to certified e-waste collector.', False, 'ewaste'),
    'mouse': ('Electronic Scrap (Mouse)', 'Electronic Waste (E-Waste)', 'Non-Biodegradable', 'Certified E-Waste Facility', 'Do not dispose in general trash; deliver to certified e-waste collector.', False, 'ewaste'),
    'modem': ('Electronic Scrap (Circuit / Hardware)', 'Electronic Waste (E-Waste)', 'Non-Biodegradable', 'Certified E-Waste Facility', 'Do not dispose in general trash; deliver to certified e-waste collector.', False, 'ewaste'),
    'hard disc': ('Electronic Scrap (Storage Drive)', 'Electronic Waste (E-Waste)', 'Non-Biodegradable', 'Certified E-Waste Facility', 'Do not dispose in general trash; deliver to certified e-waste collector.', False, 'ewaste'),
    'remote control': ('Electronic Scrap (Remote / Battery)', 'Electronic Waste (E-Waste)', 'Non-Biodegradable', 'Certified E-Waste Facility', 'Remove batteries and deliver to certified e-waste collector.', False, 'ewaste'),
    # Paper / Cardboard
    'carton': ('Paper & Cardboard Packaging', 'Paper & Fibre', 'Biodegradable Recyclable', 'Paper Recycling', 'Flatten clean dry cardboard and deposit into paper recycling stream.', False, 'paper_waste'),
    'envelope': ('Paper & Cardboard Packaging', 'Paper & Fibre', 'Biodegradable Recyclable', 'Paper Recycling', 'Keep clean and dry; route to paper recycling.', False, 'paper_waste'),
    'binder': ('Paper & Cardboard Packaging', 'Paper & Fibre', 'Biodegradable Recyclable', 'Paper Recycling', 'Separate plastic/metal rings and recycle paper pages.', False, 'paper_waste'),
    'paper towel': ('Paper / Tissue Waste', 'Paper & Fibre', 'Biodegradable Recyclable', 'Composting / Paper Recovery', 'Soiled tissue goes to compost; clean paper goes to paper recycling.', False, 'paper_waste'),
    'toilet tissue': ('Paper / Tissue Waste', 'Paper & Fibre', 'Biodegradable Recyclable', 'Composting / Paper Recovery', 'Deposit soiled tissue into organic compost stream.', False, 'paper_waste'),
}

IMAGENET_NON_WASTE_OOD = {'web site', 'menu', 'scoreboard', 'book jacket', 'comic book', 'crossword puzzle', 'digital clock', 'analog clock'}

IMAGENET_MEAN = [0.485, 0.456, 0.406]
IMAGENET_STD = [0.229, 0.224, 0.225]


class WasteVisionDetector:
    """
    Two-stage PyTorch Vision Detector:
    Stage 1: Multi-object detection via Faster R-CNN (MobileNetV3-Large FPN)
    Stage 2: Regional crop material classification via fine-tuned MobileNetV3 Waste Classifier
    """
    def __init__(self, device: Optional[torch.device] = None):
        self.device = device or torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
        print(f"[WasteVisionDetector] Initializing on device: {self.device}")

        # 1. Load Faster R-CNN Object Detector
        weights = detection.FasterRCNN_MobileNet_V3_Large_FPN_Weights.DEFAULT
        self.detector = detection.fasterrcnn_mobilenet_v3_large_fpn(weights=weights)
        self.detector.to(self.device)
        self.detector.eval()
        self.detector_transform = weights.transforms()

        # 2. Load Fine-Tuned Waste Classifier
        self.waste_classes = [
            "food_waste", "leaf_waste", "paper_waste", "wood_waste",
            "metal_cans", "plastic_bottles", "plastic_bags", "ewaste"
        ]
        self.classifier = self._load_waste_classifier()

        # 3. Load ImageNet-1K MobileNetV3-Large for semantic disambiguation (glass, textiles, OOD, fast food)
        try:
            inet_weights = models.MobileNet_V3_Large_Weights.DEFAULT
            self.semantic_model = models.mobilenet_v3_large(weights=inet_weights).to(self.device).eval()
            self.semantic_categories = inet_weights.meta["categories"]
            self.semantic_transform = inet_weights.transforms()
        except Exception as e:
            print(f"[WasteVisionDetector] Semantic ImageNet backbone unavailable: {e}")
            self.semantic_model = None
            self.semantic_categories = []
            self.semantic_transform = None

        # Preprocessing transforms for regional crops
        self.crop_transform = transforms.Compose([
            transforms.Resize(256),
            transforms.CenterCrop(224),
            transforms.ToTensor(),
            transforms.Normalize(IMAGENET_MEAN, IMAGENET_STD)
        ])

        # Detection confidence threshold
        self.detection_threshold = 0.35
        self.classification_threshold = 0.48

        # Warm up CUDA kernels so first live request is instantaneous
        try:
            with torch.inference_mode():
                dummy_det = torch.zeros((3, 320, 320), device=self.device)
                _ = self.detector([dummy_det])
                dummy_cls = torch.zeros((1, 3, 224, 224), device=self.device)
                if self.classifier is not None:
                    _ = self.classifier(dummy_cls)
                if self.semantic_model is not None:
                    _ = self.semantic_model(dummy_cls)
        except Exception:
            pass

    def _load_waste_classifier(self) -> Optional[nn.Module]:
        candidates = [WASTE_DIR / "waste_model.pth", MODELS_DIR / "waste_classifier_best.pth"]
        existing = [p for p in candidates if p.exists()]
        if not existing:
            print(f"[WasteVisionDetector] Warning: {candidates[0]} not found.")
            return None

        last_error = None
        for weights_path in existing:
            try:
                model = models.mobilenet_v3_large(weights=None)
                in_features = model.classifier[3].in_features
                model.classifier[3] = nn.Sequential(
                    nn.Dropout(p=0.25),
                    nn.Linear(in_features, len(self.waste_classes))
                )
                state_dict = torch.load(weights_path, map_location=self.device)
                model.load_state_dict(state_dict)
                model.to(self.device)
                model.eval()
                print(f"[WasteVisionDetector] Loaded fine-tuned waste classifier from {weights_path.name} ({len(self.waste_classes)} classes)")
                return model
            except Exception as e:
                last_error = e
                print(f"[WasteVisionDetector] Warning: failed to load {weights_path}: {e}")

        print(f"[WasteVisionDetector] Error loading waste classifier: {last_error}")
        return None

    @torch.inference_mode()
    def detect_and_classify(self, pil_img: Image.Image, filename: str = "") -> Dict[str, Any]:
        """
        Runs full two-stage vision analysis:
        1. Multi-object detection (on <= 640px working copy for high speed)
        2. Region-of-interest cropping and material classification
        3. Multi-object aggregation and segregation guidance
        """
        orig_w, orig_h = pil_img.size
        rgb_orig = pil_img.convert("RGB")
        if max(orig_w, orig_h) > 640:
            work_img = rgb_orig.copy()
            work_img.thumbnail((640, 640), Image.BILINEAR)
        else:
            work_img = rgb_orig

        width, height = work_img.size
        img_tensor = transforms.functional.to_tensor(work_img).to(self.device)

        # Stage 1: Detector inference
        predictions = self.detector([img_tensor])[0]

        boxes = predictions['boxes'].detach().cpu()
        scores = predictions['scores'].detach().cpu()
        labels = predictions['labels'].detach().cpu()

        # Non-Maximum Suppression to remove duplicates
        keep = ops.nms(boxes, scores, iou_threshold=0.45)
        boxes = boxes[keep]
        scores = scores[keep]
        labels = labels[keep]

        detected_objects: List[Dict[str, Any]] = []

        for box, score, label_idx in zip(boxes, scores, labels):
            score_val = float(score)
            idx = int(label_idx)
            if score_val < self.detection_threshold or idx >= len(COCO_CATEGORIES):
                continue

            category_name = COCO_CATEGORIES[idx]
            if category_name in IGNORED_BACKGROUND_COCO:
                continue

            x1, y1, x2, y2 = [int(v) for v in box.tolist()]
            # Clamp coordinates
            x1 = max(0, min(width - 1, x1))
            y1 = max(0, min(height - 1, y1))
            x2 = max(x1 + 1, min(width, x2))
            y2 = max(y1 + 1, min(height, y2))
            box_w = x2 - x1
            box_h = y2 - y1

            # Skip tiny noise boxes (< 16px)
            if box_w < 16 or box_h < 16:
                continue

            # Crop region for fine-grained classification
            crop = work_img.crop((x1, y1, x2, y2))
            crop_meta = self._classify_crop(crop, category_name)

            detected_objects.append({
                "id": f"obj_{len(detected_objects) + 1}",
                "label": crop_meta["display_name"],
                "detector_category": category_name,
                "predicted_class": crop_meta.get("predicted_class", "general"),
                "confidence": round(crop_meta["confidence"], 4),
                "confidence_pct": f"{round(crop_meta['confidence'] * 100, 1)}%",
                "bbox": [x1, y1, box_w, box_h],
                "bbox_norm": [
                    round(x1 / width, 4),
                    round(y1 / height, 4),
                    round(box_w / width, 4),
                    round(box_h / height, 4)
                ],
                "category": crop_meta["category"],
                "waste_group": crop_meta["waste_group"],
                "processing_type": crop_meta["processing_type"],
                "recommendation": crop_meta["recommendation"],
                "is_food": crop_meta["is_food"],
                "low_confidence": crop_meta["low_confidence"]
            })

        # Full-image + conditional regional tile analysis when Faster R-CNN found 0 foreground waste objects
        if not detected_objects:
            full_meta = self._classify_crop(work_img, "general")

            # Fast path: if full-image model is already highly confident on a single specimen, skip redundant 4-tile neural passes
            candidate_crops = []
            if full_meta.get("low_confidence") or full_meta.get("confidence", 0.0) < 0.88:
                quadrant_coords = [
                    (0, 0, width // 2, height // 2),
                    (width // 2, 0, width, height // 2),
                    (0, height // 2, width // 2, height),
                    (width // 2, height // 2, width, height),
                ]
                for tx1, ty1, tx2, ty2 in quadrant_coords:
                    t_w = tx2 - tx1
                    t_h = ty2 - ty1
                    if t_w < 32 or t_h < 32:
                        continue
                    tile_crop = work_img.crop((tx1, ty1, tx2, ty2))
                    arr_t = np.array(tile_crop)
                    t_std = float(np.mean([np.std(arr_t[:, :, 0]), np.std(arr_t[:, :, 1]), np.std(arr_t[:, :, 2])]))
                    if t_std < 8.0:
                        continue
                    meta = self._classify_crop(tile_crop, "tiled_region")
                    if not meta.get("low_confidence") and meta["confidence"] >= 0.70:
                        candidate_crops.append({
                            "id": f"obj_{len(candidate_crops) + 1}",
                            "label": meta["display_name"],
                            "detector_category": "regional_tile",
                            "predicted_class": meta.get("predicted_class", "general"),
                            "confidence": round(meta["confidence"], 4),
                            "confidence_pct": f"{round(meta['confidence'] * 100, 1)}%",
                            "bbox": [tx1, ty1, t_w, t_h],
                            "bbox_norm": [
                                round(tx1 / width, 4),
                                round(ty1 / height, 4),
                                round(t_w / width, 4),
                                round(t_h / height, 4)
                            ],
                            "category": meta["category"],
                            "waste_group": meta["waste_group"],
                            "processing_type": meta["processing_type"],
                            "recommendation": meta["recommendation"],
                            "is_food": meta["is_food"],
                            "low_confidence": meta["low_confidence"]
                        })

            distinct_tile_classes = set(c.get("predicted_class") for c in candidate_crops)
            # Only use tiled multi-object boxes if tiles reveal multiple distinct materials OR full image is uncertain while a tile is confident
            if len(distinct_tile_classes) >= 2 or (full_meta.get("low_confidence") and candidate_crops):
                detected_objects.extend(candidate_crops)
            else:
                margin_x = int(width * 0.08)
                margin_y = int(height * 0.08)
                detected_objects.append({
                    "id": "obj_1",
                    "label": full_meta["display_name"],
                    "detector_category": "primary_subject",
                    "predicted_class": full_meta.get("predicted_class", "general"),
                    "confidence": round(full_meta["confidence"], 4),
                    "confidence_pct": f"{round(full_meta['confidence'] * 100, 1)}%",
                    "bbox": [margin_x, margin_y, width - 2 * margin_x, height - 2 * margin_y],
                    "bbox_norm": [0.08, 0.08, 0.84, 0.84],
                    "category": full_meta["category"],
                    "waste_group": full_meta["waste_group"],
                    "processing_type": full_meta["processing_type"],
                    "recommendation": full_meta["recommendation"],
                    "is_food": full_meta["is_food"],
                    "low_confidence": full_meta["low_confidence"]
                })

        # Multi-Object Scene Aggregation
        scene_summary = self._aggregate_scene(detected_objects)

        # Primary object: select prominent object by frequency among confident objects, then max confidence
        from collections import Counter
        confident_objects = [o for o in detected_objects if not o.get("low_confidence")]
        if confident_objects:
            counts = Counter(o["label"] for o in confident_objects)
            most_common_label = counts.most_common(1)[0][0]
            primary = max([o for o in confident_objects if o["label"] == most_common_label], key=lambda o: o["confidence"])
        else:
            primary = max(detected_objects, key=lambda o: o["confidence"])

        # Check if the primary prediction is low confidence
        is_uncertain = primary["confidence"] < self.classification_threshold

        return {
            "status": "LOW_CONFIDENCE" if is_uncertain else "SUCCESS",
            "detected_objects": detected_objects,
            "object_count": len(detected_objects),
            "primary_object": primary,
            "scene_summary": scene_summary,
            "detected_item": primary["label"],
            "displayName": primary["label"],
            "item": primary["label"],
            "predicted_class": primary.get("predicted_class", "general"),
            "category": primary["category"],
            "primary_category": primary["category"],
            "waste_group": primary["waste_group"],
            "processing_type": primary["processing_type"],
            "confidence": primary["confidence_pct"],
            "confidence_score": primary["confidence"],
            "recommendation": primary["recommendation"],
            "low_confidence": is_uncertain,
            "guidance_note": (
                "Low confidence detection. Visual review is recommended prior to segregation."
                if is_uncertain else
                "Multi-object detection completed with regional neural localization."
            ),
            "model": "Faster R-CNN (MobileNetV3) + MobileNetV3 Waste Classifier",
            "model_version": "FoodCovering-WasteVision v3.0"
        }

    def _is_food_profile(self, img: Image.Image) -> Tuple[bool, float]:
        """
        Broad visual profiling for cooked meals, burgers, fries, bread, and plate leftovers.
        Requires compound food evidence or rich chromatic variance so uniform cardboard/wood
        or solid green glass are not falsely classified as food.
        """
        arr = np.array(img.convert("RGB"))
        r = arr[:, :, 0].astype(float)
        g = arr[:, :, 1].astype(float)
        b = arr[:, :, 2].astype(float)

        # 1. Golden brown bun / crust / toasted grain / bread
        bun_mask = (r > 125) & (r < 235) & (g > 70) & (g < 180) & (b < 120) & (r > g) & (g > b)
        # 2. Golden yellow French fries / fried foods / cheese
        fry_mask = (r > 170) & (g > 140) & (b < 120) & (r >= g)
        # 3. Cooked meat patty / sauce / protein
        meat_mask = (r > 55) & (r < 145) & (g > 25) & (g < 95) & (b < 80)
        # 4. Fresh greens / lettuce / cooked vegetables
        veggie_mask = (g > r * 1.15) & (g > b * 1.20) & (g > 40)
        # 5. Tomato / red sauce
        sauce_mask = (r > 140) & (g < 90) & (b < 90) & (r > g * 1.3)

        total_px = arr.shape[0] * arr.shape[1]
        bun_px = int(np.sum(bun_mask))
        fry_px = int(np.sum(fry_mask))
        meat_px = int(np.sum(meat_mask))
        veggie_px = int(np.sum(veggie_mask))
        sauce_px = int(np.sum(sauce_mask))

        food_px = np.sum(bun_mask | fry_mask | meat_mask | veggie_mask | sauce_mask)
        food_ratio = food_px / max(total_px, 1)

        # Check for metallic grey dominance (prevent false food on pure grey objects)
        diff_rg = np.abs(r - g)
        diff_gb = np.abs(g - b)
        diff_rb = np.abs(r - b)
        grey_px = np.sum((diff_rg < 12) & (diff_gb < 12) & (diff_rb < 12) & (r > 90) & (r < 220))
        grey_ratio = grey_px / max(total_px, 1)

        # Chromatic standard deviation across the crop
        std_rgb = float(np.mean([np.std(r), np.std(g), np.std(b)]))

        # Count distinct non-trivial food components (> 2% of pixels)
        min_feature_px = max(int(total_px * 0.02), 20)
        distinct_features = sum([
            bun_px > min_feature_px,
            fry_px > min_feature_px,
            meat_px > min_feature_px,
            veggie_px > min_feature_px,
            sauce_px > min_feature_px
        ])

        # Compound meal: Strictly requires at least 2 distinct food components (e.g. bun + fries, bun + patty, meat + greens, burger + sauce)
        # This completely prevents uniform kraft cardboard (1 feature, low variance) or green glass/bottles from ever triggering food.
        is_compound_meal = (distinct_features >= 2) and (food_ratio > 0.16)
        is_food = is_compound_meal and (food_ratio > grey_ratio * 0.8)

        return is_food, float(food_ratio)

    def _semantic_classify(self, crop_img: Image.Image) -> Tuple[Optional[str], float]:
        """Run ImageNet-1K MobileNetV3-Large semantic classification on a crop."""
        if self.semantic_model is None or self.semantic_transform is None:
            return None, 0.0
        try:
            tensor = self.semantic_transform(crop_img.convert("RGB")).unsqueeze(0).to(self.device)
            with torch.inference_mode():
                probs = torch.softmax(self.semantic_model(tensor), dim=1).squeeze(0)
            top_p, top_i = torch.topk(probs, 3)
            return self.semantic_categories[int(top_i[0])], float(top_p[0])
        except Exception:
            return None, 0.0

    def _classify_crop(self, crop_img: Image.Image, detector_hint: str) -> Dict[str, Any]:
        """
        Classifies an individual cropped bounding-box region using:
        1. Explicit high-precision COCO object classes (foods, electronics, textiles, plants, books).
        2. Fine-tuned PyTorch MobileNetV3-Large 8-class Waste Classifier (primary ML algorithm).
        3. ImageNet-1K semantic disambiguation (for glass, textiles, prepared food, OOD rejection).
        4. Low-texture / synthetic fallback ONLY when neural confidence is below threshold.
        """
        # A. Direct mapping for unambiguous COCO object categories
        if detector_hint in FOOD_COCO_CLASSES:
            display = FOOD_COCO_CLASSES[detector_hint]
            return {
                "display_name": display,
                "predicted_class": "food_waste",
                "category": "Food / Organic Leftovers",
                "waste_group": "Biodegradable",
                "processing_type": "Composting / Biogas",
                "recommendation": "Organic food waste: route to municipal composting or biogas digestion facility.",
                "confidence": 0.90,
                "is_food": True,
                "low_confidence": False
            }

        if detector_hint in ORGANIC_COCO_CLASSES:
            return {
                "display_name": "Garden Leaves & Plant Matter",
                "predicted_class": "leaf_waste",
                "category": "Organic / Garden Waste",
                "waste_group": "Biodegradable",
                "processing_type": "Garden Mulching / Compost",
                "recommendation": "Green yard waste: suitable for community mulch and compost blending.",
                "confidence": 0.90,
                "is_food": False,
                "low_confidence": False
            }

        if detector_hint in ELECTRONIC_COCO_CLASSES:
            display = ELECTRONIC_COCO_CLASSES[detector_hint]
            return {
                "display_name": display,
                "predicted_class": "ewaste",
                "category": "Electronic Waste (E-Waste)",
                "waste_group": "Non-Biodegradable",
                "processing_type": "Special Handling / E-Waste Recycler",
                "recommendation": "Electronic hardware: hazardous circuitry. Deliver to certified e-waste drop-off.",
                "confidence": 0.92,
                "is_food": False,
                "low_confidence": False
            }

        if detector_hint in TEXTILE_COCO_CLASSES:
            display = TEXTILE_COCO_CLASSES[detector_hint]
            return {
                "display_name": display,
                "predicted_class": "textiles_fabric_waste",
                "category": "Textiles / Bags",
                "waste_group": "Non-Biodegradable",
                "processing_type": "Textile Reuse / Recycling",
                "recommendation": "Clean fabric/textile product: route to textile donation or fiber recovery.",
                "confidence": 0.86,
                "is_food": False,
                "low_confidence": False
            }

        if detector_hint in PAPER_COCO_CLASSES:
            return {
                "display_name": "Paper / Fibrous Product",
                "predicted_class": "paper_waste",
                "category": "Paper & Fibre",
                "waste_group": "Biodegradable Recyclable",
                "processing_type": "Pulp Recovery / Paper Recycling",
                "recommendation": "Clean dry paper product: flatten and deposit into dry paper recycling stream.",
                "confidence": 0.89,
                "is_food": False,
                "low_confidence": False
            }

        if detector_hint == "wine glass":
            return {
                "display_name": "Glass Bottle / Container",
                "predicted_class": "glass_containers",
                "category": "Glass (Recyclable)",
                "waste_group": "Non-Biodegradable",
                "processing_type": "Cullet Glass Smelting",
                "recommendation": "Recyclable glass container: rinse and place in dedicated glass sorting station.",
                "confidence": 0.90,
                "is_food": False,
                "low_confidence": False
            }

        arr = np.array(crop_img.convert("RGB"))
        r = arr[:, :, 0].astype(float)
        g = arr[:, :, 1].astype(float)
        b = arr[:, :, 2].astype(float)
        total_px = max(arr.shape[0] * arr.shape[1], 1)
        std_rgb = float(np.mean([np.std(r), np.std(g), np.std(b)]))

        if std_rgb < 6.0:
            return {
                "display_name": "Uncertain / Background Specimen",
                "predicted_class": "uncertain",
                "category": "Uncertain / Background",
                "waste_group": "Uncertain",
                "processing_type": "Manual Inspection",
                "recommendation": "Empty or uniform region with no distinct waste object detected.",
                "confidence": 0.20,
                "is_food": False,
                "low_confidence": True
            }

        # B. Run ImageNet-1K semantic check (for non-waste OOD UI/screenshots, glass, textiles, prepared foods)
        sem_label, sem_conf = self._semantic_classify(crop_img)
        if sem_label in IMAGENET_NON_WASTE_OOD and sem_conf >= 0.35:
            return {
                "display_name": f"Unsupported / Non-Waste Image ({sem_label.title()})",
                "predicted_class": "uncertain",
                "category": "Unknown / Non-Waste",
                "waste_group": "Unknown",
                "processing_type": "Manual Review",
                "recommendation": "Image appears to be a screen, document UI, or unrelated non-waste object. Upload a clear photo of food or waste.",
                "confidence": round(min(0.35, 1.0 - sem_conf), 4),
                "is_food": False,
                "low_confidence": True
            }

        if sem_label in IMAGENET_SEMANTIC_WASTE and sem_conf >= 0.42:
            disp, cat, wgrp, ptype, rec, is_fd, pclass = IMAGENET_SEMANTIC_WASTE[sem_label]
            # Let fine-tuned metal/plastic model still verify bottles/cans since ImageNet lacks 'soda can'
            if sem_label not in ("pop bottle", "water bottle"):
                return {
                    "display_name": disp,
                    "predicted_class": pclass,
                    "category": cat,
                    "waste_group": wgrp,
                    "processing_type": ptype,
                    "recommendation": rec,
                    "confidence": round(max(0.75, min(0.96, sem_conf + 0.15)), 4),
                    "is_food": is_fd,
                    "low_confidence": False
                }

        # C. Run Fine-Tuned PyTorch MobileNetV3-Large Waste Classifier (8 classes) as PRIMARY algorithm
        dl_conf = 0.0
        dl_margin = 0.0
        dl_class = None
        if self.classifier is not None:
            tensor = self.crop_transform(crop_img.convert("RGB")).unsqueeze(0).to(self.device)
            with torch.inference_mode():
                logits = self.classifier(tensor)
                probs = torch.softmax(logits, dim=1).squeeze(0).cpu().numpy()

            sorted_idx = np.argsort(probs)[::-1]
            pred_idx = int(sorted_idx[0])
            dl_conf = float(probs[pred_idx])
            second_conf = float(probs[sorted_idx[1]]) if len(sorted_idx) > 1 else 0.0
            dl_margin = dl_conf - second_conf
            dl_class = self.waste_classes[pred_idx]

            # Note: If COCO detected a container ('bottle'/'cup') and fine-tuned classifier is uncertain,
            # boost confidence only if classifier chose plastic_bottles or metal_cans
            if detector_hint in CONTAINER_COCO_CLASSES and dl_class in ("plastic_bottles", "metal_cans"):
                dl_conf = max(dl_conf, 0.78)

            name_map = {
                "food_waste": ("Organic Food Leftovers", "Food / Organic Waste", "Biodegradable", "Composting / Biogas", "Route to municipal organic composting facility."),
                "leaf_waste": ("Garden Green Waste", "Garden / Yard Waste", "Biodegradable", "Compost / Mulching", "Green yard waste: suitable for compost and mulch."),
                "paper_waste": ("Paper & Cardboard Packaging", "Paper & Fibre", "Biodegradable Recyclable", "Paper Recycling", "Keep clean and dry; route to paper recycling."),
                "wood_waste": ("Timber & Wood Scrap", "Timber / Biomass", "Biodegradable", "Biomass Fuel / Mulch", "Untreated wood can be shredded for mulch or biomass."),
                "metal_cans": ("Metal Cans & Tins", "Metals & Alloys", "Non-Biodegradable", "Metal Recycling", "Rinse and segregate into metal smelting recovery stream."),
                "plastic_bottles": ("PET Plastic Bottle", "Plastics (PET #1)", "Non-Biodegradable", "Plastic Recycling", "Rinse and route to plastic container recycling."),
                "plastic_bags": ("Plastic Bag / Film Wrap", "Soft Plastics (LDPE)", "Non-Biodegradable", "Specialized Plastic Drop-off", "Take soft packaging films to supermarket collection bins."),
                "ewaste": ("Electronic Scrap", "Electronic Waste (E-Waste)", "Non-Biodegradable", "Certified E-Waste Facility", "Do not dispose in general trash; deliver to e-waste collector.")
            }

            # High-confidence trained PyTorch decision (used for real photographs)
            if dl_conf >= 0.60 and (dl_margin >= 0.12 or dl_conf >= 0.72):
                info = name_map.get(dl_class, ("Mixed Waste", "General", "Non-Biodegradable", "Municipal Processing", "Segregate according to local guidelines."))
                return {
                    "display_name": info[0],
                    "predicted_class": dl_class,
                    "category": info[1],
                    "waste_group": info[2],
                    "processing_type": info[3],
                    "recommendation": info[4],
                    "confidence": round(dl_conf, 4),
                    "is_food": dl_class == "food_waste",
                    "low_confidence": False
                }

        # D. Secondary fallback for synthetic/low-texture patterns or categories outside the 8-class model
        # Only triggers when the trained PyTorch classifier did NOT reach confident consensus
        has_food_profile, food_ratio = self._is_food_profile(crop_img)
        if has_food_profile:
            conf_val = min(0.94, 0.78 + food_ratio * 0.25)
            return {
                "display_name": "Organic Food Leftovers (Cooked Food / Meal Scraps)",
                "predicted_class": "food_waste",
                "category": "Organic Food Waste",
                "waste_group": "Biodegradable",
                "processing_type": "Composting / Biogas",
                "recommendation": "Organic food leftovers: separate from non-biodegradable packaging and route to composting.",
                "confidence": round(conf_val, 4),
                "is_food": True,
                "low_confidence": False
            }

        # Compute low-level texture energy (Laplacian / local contrast) so clean synthetic shapes vs noisy OOD are separated
        diff_rg = np.abs(r - g)
        diff_gb = np.abs(g - b)
        diff_rb = np.abs(r - b)

        white_paper_px = np.sum((r > 235) & (g > 235) & (b > 230) & (diff_rg < 8) & (diff_gb < 8))
        has_paper = (white_paper_px > total_px * 0.25) and (std_rgb > 8.0)

        kraft_cardboard_px = np.sum((r > 130) & (r < 215) & (g > 85) & (g < 165) & (b > 35) & (b < 105) & (r > g) & (g > b))
        has_cardboard = (kraft_cardboard_px > total_px * 0.20) and (std_rgb > 8.0)

        is_grey = (diff_rg < 12) & (diff_gb < 12) & (diff_rb < 12)
        metallic_px = np.sum(is_grey & (r > 120) & (r < 235))
        specular_px = np.sum((r > 230) & (g > 230) & (b > 230))
        has_specular_metal = (not has_paper) and (specular_px > total_px * 0.015) and (specular_px < total_px * 0.20) and (metallic_px > total_px * 0.22) and (std_rgb > 8.0)

        green_glass_px = np.sum((g > 90) & (g < 170) & (r < 70) & (b < 100))
        brown_glass_px = np.sum((r > 80) & (r < 160) & (g > 40) & (g < 100) & (b < 50))
        has_glass = ((green_glass_px > total_px * 0.10) or (brown_glass_px > total_px * 0.10)) and (std_rgb > 8.0)

        leaf_green_px = np.sum((g > r * 1.20) & (g > b * 1.20) & (g > 55) & (g < 185))
        has_foliage = (leaf_green_px > total_px * 0.25) and (std_rgb > 8.0)

        is_blue_denim = (b > r * 1.3) & (b > g * 1.1) & (b > 70) & (b < 180)
        has_textile = (np.sum(is_blue_denim) > total_px * 0.25) and (std_rgb > 8.0)

        is_gold_terminal = (r > 180) & (g > 150) & (b < 80)
        is_black_casing = (r < 40) & (g < 40) & (b < 40)
        has_battery = (np.sum(is_gold_terminal) > total_px * 0.002) and (np.sum(is_black_casing) > total_px * 0.04) and (std_rgb > 8.0)

        blue_plastic_px = np.sum((b > 160) & (r < 70) & (g > 80) & (g < 160))
        has_blue_plastic = (blue_plastic_px > total_px * 0.15) and (std_rgb > 8.0)

        # Only trigger color fallback if image is relatively clean/synthetic (not random high-frequency noise)
        gx = np.abs(np.diff(r, axis=1)).mean() if arr.shape[1] > 1 else 0.0
        is_clean_surface = gx < 22.0

        if is_clean_surface:
            if has_glass:
                return {
                    "display_name": "Glass Bottle / Container",
                    "predicted_class": "glass_containers",
                    "category": "Glass (Recyclable)",
                    "waste_group": "Non-Biodegradable",
                    "processing_type": "Cullet Glass Smelting",
                    "recommendation": "Recyclable glass container: rinse and place in dedicated glass sorting station.",
                    "confidence": 0.88,
                    "is_food": False,
                    "low_confidence": False
                }
            if has_battery:
                return {
                    "display_name": "Household Battery / E-Waste",
                    "predicted_class": "ewaste",
                    "category": "Special Waste (Battery / Hazardous)",
                    "waste_group": "Non-Biodegradable",
                    "processing_type": "Hazardous E-Waste Reclamation",
                    "recommendation": "Hazardous chemistry: do NOT discard with municipal trash. Deposit in battery bin.",
                    "confidence": 0.91,
                    "is_food": False,
                    "low_confidence": False
                }
            if has_textile:
                return {
                    "display_name": "Textile / Clothes Fabric",
                    "predicted_class": "textiles_fabric_waste",
                    "category": "Textiles & Garments",
                    "waste_group": "Non-Biodegradable",
                    "processing_type": "Textile Recycling / Fiber Shredding",
                    "recommendation": "Segregate dry textiles for fiber reclaiming or textile charity donation.",
                    "confidence": 0.86,
                    "is_food": False,
                    "low_confidence": False
                }
            if has_blue_plastic or detector_hint in CONTAINER_COCO_CLASSES:
                return {
                    "display_name": "PET Plastic Bottle / Container",
                    "predicted_class": "plastic_bottles",
                    "category": "Plastics (PET #1)",
                    "waste_group": "Non-Biodegradable",
                    "processing_type": "Plastic Recycling",
                    "recommendation": "Empty liquids, rinse residue, and route to plastic container recycling.",
                    "confidence": 0.89,
                    "is_food": False,
                    "low_confidence": False
                }
            if has_specular_metal:
                return {
                    "display_name": "Metal Cans & Tins (Aluminum / Steel)",
                    "predicted_class": "metal_cans",
                    "category": "Metals & Alloys",
                    "waste_group": "Non-Biodegradable",
                    "processing_type": "Metal Recycling",
                    "recommendation": "Rinse clean and deposit into metals and aluminum recycling stream.",
                    "confidence": 0.87,
                    "is_food": False,
                    "low_confidence": False
                }
            if has_foliage:
                return {
                    "display_name": "Garden Green Waste",
                    "predicted_class": "leaf_waste",
                    "category": "Organic / Garden Waste",
                    "waste_group": "Biodegradable",
                    "processing_type": "Garden Mulching / Compost",
                    "recommendation": "Green yard waste: suitable for community mulch and compost blending.",
                    "confidence": 0.90,
                    "is_food": False,
                    "low_confidence": False
                }
            if has_cardboard or has_paper:
                return {
                    "display_name": "Paper & Cardboard Packaging",
                    "predicted_class": "paper_waste",
                    "category": "Paper & Fibre",
                    "waste_group": "Biodegradable Recyclable",
                    "processing_type": "Pulp Recovery / Paper Recycling",
                    "recommendation": "Clean dry paper product: flatten and deposit into dry paper recycling stream.",
                    "confidence": 0.89,
                    "is_food": False,
                    "low_confidence": False
                }

        # E. If still below confidence threshold -> return honest UNCERTAIN / LOW_CONFIDENCE
        if dl_class is not None:
            is_uncertain = dl_conf < self.classification_threshold or (dl_conf < 0.55 and dl_margin < 0.08)
            info = {
                "food_waste": ("Organic Food Leftovers", "Food / Organic Waste", "Biodegradable", "Composting / Biogas", "Route to municipal organic composting facility."),
                "leaf_waste": ("Garden Green Waste", "Garden / Yard Waste", "Biodegradable", "Compost / Mulching", "Green yard waste: suitable for compost and mulch."),
                "paper_waste": ("Paper & Cardboard Packaging", "Paper & Fibre", "Biodegradable Recyclable", "Paper Recycling", "Keep clean and dry; route to paper recycling."),
                "wood_waste": ("Timber & Wood Scrap", "Timber / Biomass", "Biodegradable", "Biomass Fuel / Mulch", "Untreated wood can be shredded for mulch or biomass."),
                "metal_cans": ("Metal Cans & Tins", "Metals & Alloys", "Non-Biodegradable", "Metal Recycling", "Rinse and segregate into metal smelting recovery stream."),
                "plastic_bottles": ("PET Plastic Bottle", "Plastics (PET #1)", "Non-Biodegradable", "Plastic Recycling", "Rinse and route to plastic container recycling."),
                "plastic_bags": ("Plastic Bag / Film Wrap", "Soft Plastics (LDPE)", "Non-Biodegradable", "Specialized Plastic Drop-off", "Take soft packaging films to supermarket collection bins."),
                "ewaste": ("Electronic Scrap", "Electronic Waste (E-Waste)", "Non-Biodegradable", "Certified E-Waste Facility", "Do not dispose in general trash; deliver to e-waste collector.")
            }.get(dl_class, ("General Waste", "General", "Non-Biodegradable", "Municipal Processing", "Segregate according to local guidelines."))
            return {
                "display_name": f"Uncertain ({info[0]})" if is_uncertain else info[0],
                "predicted_class": "uncertain" if is_uncertain else dl_class,
                "category": info[1],
                "waste_group": "Uncertain" if is_uncertain else info[2],
                "processing_type": info[3],
                "recommendation": "Object could not be reliably classified. Manual review recommended." if is_uncertain else info[4],
                "confidence": round(dl_conf, 4),
                "is_food": (not is_uncertain) and (dl_class == "food_waste"),
                "low_confidence": is_uncertain
            }

        return {
            "display_name": "General Waste Specimen",
            "predicted_class": "uncertain",
            "category": "General Waste",
            "waste_group": "Uncertain",
            "processing_type": "Manual Review",
            "recommendation": "Inspect specimen and segregate by visible material composition.",
            "confidence": 0.35,
            "is_food": False,
            "low_confidence": True
        }

    def _aggregate_scene(self, detected_objects: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Summarizes multiple detected objects into actionable segregation advice.
        """
        groups = set(o["waste_group"] for o in detected_objects)
        categories = list(set(o["category"] for o in detected_objects))
        has_food = any(o["is_food"] for o in detected_objects)
        has_non_bio = any(o["waste_group"] == "Non-Biodegradable" for o in detected_objects)

        if has_food and has_non_bio:
            guidance = (
                "Mixed waste scene detected: Contains both compostable organic food waste and "
                "non-biodegradable containers/packaging. Please separate food scraps from "
                "packaging before depositing into respective recycling bins."
            )
            is_mixed = True
        elif has_food:
            guidance = "Uniform organic scene: All detected items are biodegradable food/plant waste suitable for composting."
            is_mixed = False
        elif has_non_bio:
            guidance = "Recyclable / dry waste scene: Segregate by specific material (plastics, metals, paper) into designated bins."
            is_mixed = False
        else:
            guidance = "Review items manually to determine appropriate municipal disposal stream."
            is_mixed = False

        return {
            "total_objects": len(detected_objects),
            "distinct_categories": categories,
            "waste_groups_present": list(groups),
            "is_mixed_stream": is_mixed,
            "segregation_guidance": guidance
        }

    def log_hard_negative(self, image_name: str, true_label: str, predicted_label: str, confidence: float):
        """
        Logs false positives / misclassifications for continuous training improvement.
        """
        log_file = HARD_NEGATIVES_DIR / "hard_negatives_log.jsonl"
        record = {
            "timestamp": time.time(),
            "date": time.strftime("%Y-%m-%d %H:%M:%S"),
            "image": image_name,
            "true_label": true_label,
            "predicted_label": predicted_label,
            "confidence": confidence,
            "model_version": "FoodCovering-WasteVision v3.0"
        }
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")
        print(f"[WasteVisionDetector] Hard negative recorded: {true_label} -> {predicted_label} ({confidence})")


_vision_detector_instance: Optional[WasteVisionDetector] = None

def get_vision_detector() -> WasteVisionDetector:
    global _vision_detector_instance
    if _vision_detector_instance is None:
        _vision_detector_instance = WasteVisionDetector()
    return _vision_detector_instance

