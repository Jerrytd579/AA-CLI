"""Run the same offline checks on any checkout with python -m tests.portable.

The full discovery run also exercises local recordings when present. This
smaller set uses generated pixels, transcribed labels and scripted input.
A missing test, skipped check or unexpected failure makes the command fail.
"""

import sys
import unittest


def cases(group, *methods):
    """Select individual tests when neighboring methods need a private screenshot."""
    return (f"{group}.{method}" for method in methods)


# Reference the ordinary tests so full discovery and this small run cannot drift.
# Include complete groups whenever all of their cases work on a clean checkout.
CHECKS = (
    "navigation.test_legend",
    "navigation.test_spawn",
    *cases(
        "navigation.test_teleport.Teleport",
        "test_oversized_and_closing_picker_use_small_crops_without_a_full_read",
        "test_expanding_regular_stages_card_uses_the_settled_tile_on_first_press",
        "test_small_picker_uses_title_only_and_never_clicks_a_missing_card",
    ),
    *cases(
        "config.test_cli.CliTests",
        "test_independent_spa_commands_preserve_defaults_and_report_exact_deadlines",
        "test_spa_rejects_incomplete_or_invalid_curses_without_changing_the_plan",
    ),
    "gameplay.test_checkpoints.QueueRecovery.test_queued_teams_use_their_own_spa_on_first_field_and_resume",
    "storage.test_history_window",
    "storage.test_recording.ReplayTests.test_replay_restores_every_priority_the_gui_can_save",
    "storage.test_recording.ReplayTests.test_walk_replays_turn_frame_before_the_next_leg_and_keeps_old_tapes",
    *cases(
        "desktop.test_walk_input.Walking",
        "test_continuous_turns_do_not_lift_the_shared_key_or_restart_it",
        "test_event_interruption_preserves_only_unfinished_time_on_the_last_turn",
        "test_right_side_room_selector_stops_the_approach_before_another_turn",
        "test_stopping_while_reading_a_turn_sends_no_new_key",
        "test_turn_stops_when_player_owns_next_key_or_frame_check_fails",
    ),
    "gameplay.test_walk_lane.LaneWalkTests.test_keys_release_on_two_misses_then_recheck_while_stationary",
    "vision.test_minimap",
    "gameplay.test_resume",
    "modes.test_summer_route",
    *cases(
        "gameplay.test_idle.Inactivity",
        "test_misty_pad_recovers_without_a_jump_even_after_a_bad_capture",
        "test_legend_selector_error_stops_at_the_original_menu",
        "test_recent_input_and_pause_extend_the_first_ten_minutes",
        "test_operator_activity_restarts_ten_minutes_even_when_the_input_tick_wraps",
        "test_operator_input_during_final_frame_check_cancels_space",
        "test_summer_card_or_result_arriving_during_the_final_check_blocks_space",
        "test_deferred_elfy_switch_requires_a_full_interval_after_completion",
    ),
    "gameplay.test_receipts.SupportReceipts",
    "gameplay.test_support_votes",
    "gameplay.test_support_cycles",
    "gameplay.test_ritual",
    *cases(
        "gameplay.test_crowded_placement.CrowdedPlacement",
        "test_otherworldly_plane_prioritizes_ground_near_first_ceo",
        "test_retry_does_not_fabricate_limit_or_lose_pending_click",
        "test_empty_field_keeps_retrying_without_upgrades",
        "test_resume_after_max_without_restarting_finished_towers",
        "test_continuous_retries_rotate_without_resetting_the_search_after_max",
    ),
    *cases(
        "gameplay.test_direct.Direct",
        "test_wrong_support_panel_never_receives_upgrade_clicks",
        "test_same_slot_copies_retire_individually_then_leave_panel_closed",
        "test_duplicate_requires_another_selection_after_apparent_max",
        "test_waiting_farms_share_one_observation_without_releasing_priorities",
        "test_farm_waits_hold_team_spending_until_every_copy_is_max",
        "test_late_farm_joins_before_the_next_damage_upgrade",
        "test_both_buff_units_wait_for_all_other_copies",
    ),
    *cases(
        "gameplay.test_direct.UnitRecovery",
        "test_foreign_max_then_shadow_at_another_point",
        "test_existing_slots_get_checked_before_an_unfinished_support_can_block_them",
        "test_active_upgrade_recovers_focus_without_forgetting_a_copy",
        "test_one_overview_only_after_direct_completion",
    ),
    *cases(
        "gameplay.test_commander.Commander",
        "test_first_field_and_repeat_keep_the_snapshot_but_clear_activations",
        "test_signed_spa_drives_real_switch_deadlines_and_the_other_groups_reset",
        "test_placement_quota_separate_from_game_cap",
        "test_windsong_absolute_times_and_no_extra_casts",
        "test_sylph_uses_four_of_six_and_only_switches_each_copy_once",
        "test_sylph_cannot_borrow_a_windsong_or_base_elfy",
        "test_mixed_team_reserves_each_group_and_checks_title",
        "test_counter_without_positions_does_not_start",
        "test_late_second_press_does_not_move_later_deadlines",
        "test_partial_reset_disables_only_on_and_waits",
    ),
    *cases(
        "modes.test_dungeon_entry.DungeonEntry",
        "test_boss_with_shop_pins_preview_then_enters_on_the_original_key",
        "test_obscured_enter_gets_one_verified_hover_clear_of_the_text",
        "test_boss_needs_both_edges_and_a_readable_final_depth",
        "test_focus_recovery_retains_the_new_board_and_rechecks_the_hover",
        "test_next_room_preview_is_not_a_loss_even_after_a_retry",
        "test_same_depth_checks_the_life_at_hover_and_withholds_a_third_attempt",
        "test_post_boss_restart_must_observe_lobby_before_using_a_key",
        "test_navigation_retry_cannot_repeat_an_unconfirmed_key_request",
    ),
    "modes.test_stadium_route.StadiumRepeatTests",
    "modes.test_stadium_route.StadiumHordesTests",
    *cases(
        "modes.test_stadium_route.StadiumEntryTests",
        "test_hover_spelling_requires_an_exact_second_crop_and_consistent_numbers",
        "test_clipped_button_and_conflicting_numbers",
    ),
    *cases(
        "modes.test_misty_route.MistyRouteTests",
        "test_tree_and_night_scenery_keep_the_walk_continuous_until_the_menu",
        "test_unit_level_suffix_does_not_choose_or_change_the_stage",
        "test_dismiss_only_a_misty_mode_dialog_then_verify_the_underlying_stage",
        "test_selector_and_party_must_survive_hover",
        "test_whole_private_route",
        "test_repeat_resets_auto_but_stops_at_goal",
        "test_hidden_title_only_after_verified_launch_with_two_misty_start_votes",
        "test_named_launch_skips_full_reads_during_loading_and_two_start_votes",
        "test_wide_night_title_overrides_day_launch_even_with_village_defenses",
        "test_late_locks_and_ambiguous_hover",
        "test_unrelated_countdown_does_not_lock_the_night_stage",
        "test_two_readings_before_attaching_to_an_existing_wave",
    ),
    *cases(
        "vision.test_rewards.ResultCredits",
        "test_number_wave_room_and_button_must_stay_identical",
        "test_gem_icon_and_positive_number_require_a_supported_result",
        "test_result_sheet_cannot_double_count_or_override_another_amount",
        "test_replay_clips_the_lower_icon_edge_but_cannot_create_a_purchase_or_pearl",
    ),
    *cases(
        "gameplay.test_resource_goals.RewardTasks",
        "test_mansion_gems_stop_before_next_room",
        "test_mansion_cannot_advance_a_different_room_with_the_same_button",
        "test_unreadable_goal_holds_queue_even_when_other_currency_was_clear",
        "test_interrupted_match_and_old_result_at_launch_give_no_credit",
    ),
)


def main():
    """Treat a skipped check as missing evidence and identify it for the developer."""
    suite = unittest.TestSuite()
    for name in CHECKS:
        group = unittest.defaultTestLoader.loadTestsFromName("tests." + name)
        if not group.countTestCases():
            print(f"No checks found in tests.{name}", file=sys.stderr)
            return 1
        suite.addTests(group)
    # Keep the simulated gameplay logs with the failed check, if there is one.
    result = unittest.TextTestRunner(buffer=True).run(suite)
    for test, reason in result.skipped:
        print(f"Required check skipped | {test} | {reason}", file=sys.stderr)
    return int(not result.testsRun or not result.wasSuccessful() or bool(result.skipped))


if __name__ == "__main__":
    raise SystemExit(main())
