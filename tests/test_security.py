from app.security import generate_api_key, hash_api_key, verify_api_key_token


def test_api_key_is_prefixed_and_only_valid_hash_matches():
    token = generate_api_key()
    stored_hash = hash_api_key(token)

    assert token.startswith("vb_live_")
    assert verify_api_key_token(token, stored_hash)
    assert not verify_api_key_token(token + "wrong", stored_hash)
