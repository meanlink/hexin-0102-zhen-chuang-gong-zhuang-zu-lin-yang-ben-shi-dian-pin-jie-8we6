"""Expose sample operational, replay and lineage commands to CLI and HTTP."""
from domain import events, exports, features, labeler, queue, rentals, windows

VIEW = ("viewer","operator","admin")
OPERATE = ("operator","admin")
CONTROL = ("admin",)

OPERATIONS = {
    "instrument-request":(rentals.create_request,OPERATE),
    "record-quote-exposure":(rentals.expose,OPERATE),
    "cancel-rental-request":(rentals.cancel_request,OPERATE),
    "quote-history":(rentals.quote_history,VIEW),
    "activate-feature-contract":(features.activate,CONTROL),
    "append-feature-point":(features.add_point,OPERATE),
    "quote-features":(features.quote_features,VIEW),
    "feature-contract-history":(features.profile_history,VIEW),
    "append-equipment-event":(events.append,OPERATE),
    "equipment-timeline":(events.exposure_timeline,OPERATE),
    "review-late-arrivals":(events.review_lane,OPERATE),
    "advance-watermark":(windows.advance,CONTROL),
    "watermark-book":(windows.visible_boundaries,VIEW),
    "quote-training-label":(labeler.inspect,VIEW),
    "preview-sample-export":(exports.preview,OPERATE),
    "freeze-training-export":(exports.freeze,CONTROL),
    "download-training-export":(exports.download,OPERATE),
    "download-training-matrix":(exports.training_matrix,OPERATE),
    "compare-training-exports":(exports.difference,OPERATE),
    "sample-correction-queue":(exports.corrections,OPERATE),
    "register-queue-ticket":(queue.register_ticket,OPERATE),
    "open-rental-queue-quote":(queue.open_quote,OPERATE),
    "rental-queue-quote":(queue.lookup_quote,VIEW),
    "record-queue-review":(queue.record_review,CONTROL),
}

NO_REPLAY = frozenset({
    "quote-history","quote-features","feature-contract-history","equipment-timeline","review-late-arrivals","watermark-book","quote-training-label",
    "preview-sample-export","download-training-export","download-training-matrix","compare-training-exports","sample-correction-queue","rental-queue-quote",
})

worker_once = exports.detect_drift
