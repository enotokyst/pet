from conftest import simultaneous, deck_text


def test_parallel_users_create_and_export_without_content_leak(actors):
    alice,bob = actors
    records = simultaneous([lambda: alice.create('alice-race-unique'), lambda: bob.create('bob-race-unique')])
    assert records[0][0] != records[1][0]
    responses = simultaneous([
        lambda: alice.request('POST',records[0][0].removesuffix('/edit')+'/generate'),
        lambda: bob.request('POST',records[1][0].removesuffix('/edit')+'/generate'),
    ])
    for i, response in enumerate(responses):
        assert response.status_code == 200
        own, foreign = [('alice-race-unique','bob-race-unique'),('bob-race-unique','alice-race-unique')][i]
        content = deck_text(response.content)
        assert own in content and foreign not in content
    assert bob.request('GET',records[0][0]).status_code == 403


def test_same_presentation_parallel_exports_are_valid(actors):
    alice = actors[0]
    edit,_ = alice.create('same-document-race')
    endpoint = edit.removesuffix('/edit')+'/generate'
    results = simultaneous([lambda:alice.request('POST',endpoint),lambda:alice.request('POST',endpoint)])
    for result in results:
        assert result.status_code == 200
        assert 'same-document-race' in deck_text(result.content)
    # Последним опубликованным файлом должен быть один из законченных экспортов.
    assert alice.request('GET',edit.removesuffix('/edit')+'/download').content in [r.content for r in results]


def test_parallel_writes_do_not_modify_other_user_document(actors):
    alice, bob = actors
    records = [alice.create('initial-a'), bob.create('initial-b')]
    def write(actor, record, text):
        edit, slide = record
        return actor.request('POST', edit, data={'action':'save_all',
            f'title_{slide}':text, f'text_{slide}':text})
    results = simultaneous([lambda:write(alice,records[0],'written-a'),lambda:write(bob,records[1],'written-b')])
    assert all(r.status_code == 303 for r in results)
    for actor, record, own, other in [(alice,records[0],'written-a','written-b'),(bob,records[1],'written-b','written-a')]:
        preview = actor.request('GET',record[0].removesuffix('/edit')+'/preview')
        assert own in preview.text and other not in preview.text
