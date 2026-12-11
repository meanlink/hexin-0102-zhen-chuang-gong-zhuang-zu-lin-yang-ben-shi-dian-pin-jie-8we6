"""As-of label joins, independent watermarks and late ground truth."""
from domain import events, seed, windows
from runtime.errors import BusinessError
from tests.desk import DeskTest


class LabelTests(DeskTest):
    def test_return_lane_must_close_independently(self):
        result = self.label(clock="12:22:00")
        self.assertEqual(result["state"],"pending_window")
        self.assertEqual(result["waiting_for"],["returns"])
        self.assertNotIn("label",result)

    def test_other_quote_exposure_has_no_training_label(self):
        result = self.label("QUOTE-ASH-OLD")
        self.assertEqual(result["state"],"other_quote_accepted")
        self.assertEqual(result["accepted_quote"],"QUOTE-ASH")
        self.assertNotIn("label",result)

    def test_reused_asset_return_never_labels_earlier_rental(self):
        ash,elm = self.label(),self.label("QUOTE-ELM")
        self.assertEqual((ash["label"],elm["label"]),(0,1))
        self.assertEqual(ash["label_reason"],"no_return")
        self.assertIsNone(ash["return_event"])
        self.assertEqual(elm["return_event"],"IN-ELM")

    def test_late_arrival_updates_only_the_new_knowledge_cut(self):
        initial = self.label()
        self.accept_correction()
        same_time = self.label()
        updated = self.label(clock="13:45:00")
        self.assertEqual(same_time,initial)
        self.assertEqual(updated["label"],1)
        self.assertTrue(updated["label_evidence"]["late_arrival"])
        self.assertEqual(updated["features"],initial["features"])

    def test_completion_regression_is_rejected(self):
        payload = {"lane":"returns","expected_generation":1,"complete_until":seed.instant("11:00:00"),
                   "observed_at":seed.instant("12:45:00"),"reference":"DOCK-MISROUTED"}
        with self.assertRaisesRegex(BusinessError,"cannot regress"):
            windows.advance(self.conn,payload)
        self.assertEqual(windows.lane_head(self.conn,"returns")["generation"],1)

    def test_roi_end_boundary_counts_return_at_exact_deadline(self):
        self.accept_correction(event_at="11:00:00")
        revealed = self.label(clock="13:40:00")
        self.assertEqual(revealed["label"],1)
        self.assertEqual(revealed["label_evidence"]["returned_at"],revealed["deadline"])

    def test_actual_tardy_return_stays_negative(self):
        self.accept_correction(event_at="11:03:00")
        revealed = self.label(clock="13:40:00")
        self.assertEqual(revealed["label"],0)
        self.assertEqual(revealed["label_reason"],"after_due")
        self.assertEqual(revealed["return_event"],"IN-ASH-PAPER")

    def test_quote_with_too_few_usable_points_does_not_export_after_maturity(self):
        checkout = seed.evt("OUT-ASH",event_ref="OUT-FIR",rental="RENT-FIR",quote="QUOTE-FIR",asset="TOOL-77",
                           event_at="11:17:00",seen_at="12:27:00")
        events.append(self.conn,checkout)
        result = self.label("QUOTE-FIR","13:40:00")
        self.assertEqual(result["state"],"insufficient_features")
        self.assertFalse(result["features"]["adequate"])
        self.assertNotIn("label",result)

    def test_source_watermark_cannot_close_beyond_observation_clock(self):
        request = {"lane":"returns","expected_generation":1,"complete_until":seed.instant("14:00:00"),
                   "observed_at":seed.instant("13:45:00"),"reference":"RECONCILE-RETURN-02"}
        with self.assertRaises(BusinessError) as failure:
            windows.advance(self.conn,request)
        self.assertEqual(failure.exception.code,"watermark_future")
        visible = windows.visible_boundaries(self.conn,{"as_of":seed.instant("13:45:00")})
        self.assertEqual(visible["sources"]["returns"]["generation"],1)
