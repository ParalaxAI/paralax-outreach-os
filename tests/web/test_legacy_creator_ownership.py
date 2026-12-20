
def test_other_user_cannot_read_or_mutate_saved_draft(admin_client, member_client, factory, users, clock):
    from paralax.services.campaign_creator import start_creation

    with factory() as session:
        row = start_creation(
            session,
            user=users["admin"],
            inputs={
                "mode": "manual",
                "business": "Assistant",
                "customer": "Clinics",
                "geography": "UAE",
            },
            clock=clock,
        )
        session.commit()
        draft_id = row.id
    assert member_client.get(f"/creator/{draft_id}").status_code == 404
    assert member_client.get(f"/creator/{draft_id}/status").status_code == 404
