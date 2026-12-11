"""Frozen training rows, stable digest and corrective label lineage."""
from domain import exports, seed
from runtime import dispatch
from runtime.errors import BusinessError
from tests.desk import DeskTest


class ExportTests(DeskTest):
    def test_export_stores_only_chosen_covered_exposures(self):
        result = seed.freeze(self.conn,"EXPORT-FIRST")
        self.assertEqual(result["export"]["row_count"],2)
        self.assertEqual(result["status_counts"]["not_adopted"],1)
        data = exports.download(self.conn,{"export":"EXPORT-FIRST"})
        self.assertEqual([row["quote"] for row in data["records"]],["QUOTE-ASH","QUOTE-ELM"])
        self.assertEqual(data["manifest"]["return_gen"],1)

    def test_future_arrival_keeps_older_preview_signature_unchanged(self):
        interval = seed.cohort_args()
        preview = exports.preview(self.conn,interval)
        self.accept_correction()
        again = exports.preview(self.conn,interval)
        self.assertEqual(again["digest"],preview["digest"])

    def test_export_diff_explains_late_receipt_without_mutating_snapshot(self):
        seed.freeze(self.conn,"EXPORT-FIRST")
        first = exports.download(self.conn,{"export":"EXPORT-FIRST"})
        self.accept_correction()
        seed.freeze(self.conn,"EXPORT-NEXT","13:45:00")
        difference = exports.difference(self.conn,{"previous":"EXPORT-FIRST","current":"EXPORT-NEXT"})
        self.assertEqual(difference["changes"],[{
            "quote":"QUOTE-ASH","from_label":0,"to_label":1,"same_features":True,
            "from_return":None,"to_return":"IN-ASH-PAPER",
        }])
        self.assertEqual(exports.download(self.conn,{"export":"EXPORT-FIRST"}),first)

    def test_latest_immutable_batch_reports_drift_for_retraining(self):
        seed.freeze(self.conn,"EXPORT-FIRST")
        self.accept_correction()
        exports.detect_drift(self.conn)
        report = exports.corrections(self.conn,{"export":"EXPORT-FIRST"})
        [row] = report["pending_drift"]
        self.assertEqual((row["quote"],row["old_label"],row["proposed_label"]),("QUOTE-ASH",0,1))
        self.assertEqual(row["proposed_return"],"IN-ASH-PAPER")

    def test_freeze_invalidates_preview_when_visible_source_rows_change(self):
        scope = seed.cohort_args("13:45:00")
        prior = exports.preview(self.conn,scope)
        self.accept_correction()
        payload = {**scope,"export":"EXPORT-STALE","owner_ref":"SHIFT-LEAD-19","expected_digest":prior["digest"]}
        with self.assertRaisesRegex(BusinessError,"changed after preview"):
            exports.freeze(self.conn,payload)

    def test_empty_dataset_refuses_freeze_even_with_valid_digest(self):
        scope = seed.cohort_args("11:12:00")
        preview = exports.preview(self.conn,scope)
        self.assertFalse(preview["samples"])
        payload = {**scope,"export":"EXPORT-EMPTY","owner_ref":"SHIFT-LEAD-20","expected_digest":preview["digest"]}
        with self.assertRaisesRegex(BusinessError,"No trainable samples"):
            exports.freeze(self.conn,payload)

    def test_operator_can_preview_but_not_freeze_training_snapshot(self):
        scope = seed.cohort_args()
        preview = dispatch.invoke("preview-sample-export",scope,"operator",self.path)
        payload = {**scope,"export":"EXPORT-AUTH","owner_ref":"SHIFT-LEAD-21","expected_digest":preview["digest"]}
        with self.assertRaises(BusinessError) as error:
            dispatch.invoke("freeze-training-export",payload,"operator",self.path)
        self.assertEqual(error.exception.status,403)

    def test_training_matrix_separates_features_targets_and_late_provenance(self):
        self.accept_correction()
        seed.freeze(self.conn,"EXPORT-MATRIX","13:45:00")
        matrix = exports.training_matrix(self.conn,{"export":"EXPORT-MATRIX"})
        self.assertEqual(matrix["contract"],2)
        self.assertEqual(matrix["targets"],[1,1])
        columns = matrix["features"][0]
        self.assertEqual(columns,{"asset_class":"tower","listed_cents":5400,"planned_minutes":120,
                                  "pickup_channel":"qr","depot_queue_seconds":75,"asset_turns":57,"crew_returns":7})
        self.assertNotIn("IN-ASH-PAPER",exports.encode(matrix))
        with self.assertRaisesRegex(BusinessError,"no sample under that contract"):
            exports.training_matrix(self.conn,{"export":"EXPORT-MATRIX","contract":1})
