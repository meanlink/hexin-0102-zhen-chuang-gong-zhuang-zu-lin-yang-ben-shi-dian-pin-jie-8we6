"""Producer contract projection and dual timeline visibility."""
from domain import features, rentals, seed
from runtime.errors import BusinessError
from tests.desk import DeskTest


class FeatureTests(DeskTest):
    def get(self,key="QUOTE-ASH"):
        return features.quote_features(self.conn,{"quote":key})

    def test_unit_switch_across_contract_preserves_two_historical_quotes(self):
        early,revised = self.get("QUOTE-ASH-OLD"), self.get()
        self.assertEqual((early["contract"],revised["contract"]),(1,2))
        self.assertEqual((early["values"]["depot_queue"]["value"],revised["values"]["depot_queue"]["value"]),(300,75))
        self.assertEqual(revised["values"]["depot_queue"]["canonical_unit"],"seconds")

    def test_future_measurement_and_late_knowledge_are_excluded(self):
        version = self.get()
        self.assertEqual(version["values"]["asset_turns"]["point_ref"],"POINT-TOOL-BASE")
        self.assertEqual(version["values"]["depot_queue"]["point_ref"],"POINT-QUEUE-SECONDS")
        self.assertEqual(self.get("QUOTE-ELM")["values"]["asset_turns"]["point_ref"],"POINT-TOOL-LATE")

    def test_new_append_backdated_before_quote_does_not_rewrite_features(self):
        before = self.get()
        new_row = seed.point_for("POINT-QUEUE-SECONDS",point_ref="POINT-BACKDATED-QUEUE",
                                 measured_at="08:08:00",visible_at="08:09:00",raw_value=6)
        written = features.add_point(self.conn,new_row)
        self.assertGreater(written["seq"],before["feature_cut"])
        self.assertEqual(self.get(),before)

    def test_new_producer_profile_needs_explicit_mapping(self):
        patch = seed.point_for("POINT-QUEUE-SECONDS",point_ref="POINT-QUEUE-R3",producer_version=3,
                               measured_at="11:16:00",visible_at="11:17:00")
        features.add_point(self.conn,patch)
        rental = seed.quote_for("QUOTE-FIR",quote="QUOTE-FIR-FLAG",offered_at="11:20:00")
        rentals.expose(self.conn,rental)
        detail = self.get("QUOTE-FIR-FLAG")["values"]
        self.assertEqual(detail["depot_queue"]["status"],"incompatible")
        self.assertIsNone(detail["depot_queue"]["value"])

    def test_suspect_tool_points_do_not_unlock_training(self):
        report = self.get("QUOTE-FIR")
        self.assertEqual(report["values"]["asset_turns"]["status"],"suspect")
        self.assertFalse(report["adequate"])

    def test_feature_freshness_boundary_retains_exact_max_age(self):
        point = seed.point_for("POINT-QUEUE-SECONDS",point_ref="POINT-QUEUE-BOUNDARY",
                               measured_at="09:00:00",visible_at="09:01:00")
        features.add_point(self.conn,point)
        rentals.expose(self.conn,seed.quote_for("QUOTE-FIR",quote="QUOTE-FIR-FRESH"))
        detail = self.get("QUOTE-FIR-FRESH")["values"]["depot_queue"]
        self.assertEqual(detail["status"],"usable")
        self.assertEqual(detail["value"],75)

    def test_contract_cannot_move_older_offer_coordinates(self):
        attempted = seed.contract(3,active_from=seed.instant("08:30:00"))
        with self.assertRaisesRegex(BusinessError,"recorded quote"):
            features.activate(self.conn,attempted)

    def test_feature_event_identity_must_remain_stable(self):
        point = seed.point_for("POINT-TOOL-BASE")
        self.assertTrue(features.add_point(self.conn,point)["deduplicated"])
        with self.assertRaisesRegex(BusinessError,"different contents"):
            features.add_point(self.conn,{**point,"raw_value":58})

    def test_contract_history_reports_new_unit_producer_pair(self):
        old,new = features.profile_history(self.conn,{})["contracts"]
        self.assertEqual(new["added_rules"],[("depot_queue",2,"seconds")])
        self.assertEqual(new["removed_rules"],[])
        self.assertNotEqual(old["active_from"],new["active_from"])
