"""Where flowscribe reaches the calls that have no generated method, for the REST catalogue.

`BY_PATH` covers the paths the app calls outside its standard request method; `BY_FUNCTION` covers rows
whose path the app computes at run time, keyed by the app function that makes the call. Update both when a
hand-written method is added or renamed; `tests/test_handwritten_map.py` checks that each named method exists.
"""

BY_PATH = {
    "/api/v1/automations/actions/gmail/send": "`flow.account.gmail_send` (guarded)",
    "/api/v1/contacts/{contact_id}": "`flow.api.get_contact`, `flow.api.update_contact`",
    "/api/v1/dictionary/shared": "`flow.dictionary.team`",
    "/api/v1/enterprise/consent/notice/claim": "`flow.account.consent_notice` (guarded)",
    "/api/v1/enterprise/consent/notice/confirm": "`flow.account.consent_notice` (guarded)",
    "/api/v1/enterprise/consent/notice/release": "`flow.account.consent_notice` (guarded)",
    "/api/v1/enterprise/seat-requests": "`flow.account.request_full_seat` (guarded), `flow.account.seat_request_status`",
    "/api/v1/internal/labs/extensions": "not implemented (staff only)",
    "/api/v1/internal/labs/extensions/token": "not implemented (staff only)",
    "/api/v1/meetings/shared/{id}/summary-language": "`flow.meetings.summary_language`, `flow.meetings.set_summary_language` (guarded)",
    "/api/v1/meetings/{id}/summary-language": "`flow.meetings.summary_language`, `flow.meetings.set_summary_language`",
    "/api/v1/meetings/{id}/audio-uploads/{id}": "`flow.meetings.upload` with `multipart=True`",
    "/api/v1/meetings/{id}/live-transcript/upload-url": "`flow.meetings.live_transcript_upload_url`",
    "/api/v1/meetings/{id}/refine/canary-diagnostics": "`flow.meetings.refine_diagnostics`",
    "/api/v1/meetings/{id}/refine/reset": "`flow.meetings.upload`",
    "/api/v1/meetings/{id}/report": "`flow.meetings.send_report` (guarded)",
    "/api/v1/meetings/{id}/speaker-observations/upload-url": "`flow.meetings.speaker_observations_upload_url`",
    "/api/v1/meetings/{id}/upload-url": "`flow.meetings.upload`",
    "/api/v1/meetings/{meeting_id}/speaker-contact": "`flow.api.assign_speaker_contact`",
    "/api/v1/notetaker-chats/{chat_id}/messages": "`flow.api.get_notetaker_chat_messages`",
    "/api/v1/support/usage-data-erasure/self": "`flow.account.erase_usage_data` (guarded), `flow.account.usage_data_erasure_status`",
    "/api/v1/sync/ws": "`flow.events`",
    "/api/v1/sync/ws/meeting": "not reached: the server closes it with `not_enabled` for the account tested (1 Dec; sockets.md)",
    "/api/v1/transform/apply/dynamic/stream": "`flow.text.transform`",
    "/api/v1/transform/apply/stream": "`flow.text.apply_suggestion_stream`",
    "/api/v1/user/claim_trial_extension": "`flow.account.claim_trial_extension` (guarded)",
    "/api/v1/user/onboarding_complete": "`flow.account.complete_onboarding` (guarded)",
    "/api/v1/voice-actions/realtime": "`flow.voice_action`",
    "/api/v1/wispr-memory": "`flow.memory`",
    "/llm/dictation": "`flow.dictation.transcribe_http`",
}

BY_FUNCTION = {
    "getFirefliesImportCatalog": '`flow.imports("fireflies").catalog`',
    "getZoomImportCatalog": '`flow.imports("zoom").catalog`',
    "fetchVoiceProfileWithStatus": "`flow.text.voice_profile`",
    "requestFullSeat": "`flow.account.request_full_seat` (guarded)",
    "getFullSeatRequest": "`flow.account.seat_request_status`",
    "startUsageDataErasure": "`flow.account.erase_usage_data` (guarded)",
    "getUsageDataErasureStatus": "`flow.account.usage_data_erasure_status`",
    "getTeamDictionary": "`flow.dictionary.team`",
    "sendConnectorAction": "`flow.account.gmail_send`, `flow.account.consent_notice` (guarded)",
    "completeOnboarding": "`flow.account.complete_onboarding` (guarded)",
    "claimTrialExtension": "`flow.account.claim_trial_extension` (guarded)",
}
