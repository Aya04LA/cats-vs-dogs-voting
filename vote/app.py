import json
import os
import re
import secrets

import redis
from flask import Flask, redirect, render_template, request

app = Flask(__name__)

OPTIONS = {'a': 'Cats', 'b': 'Dogs'}
ONE_YEAR = 60 * 60 * 24 * 365

# Connect to Redis (REDIS_URL includes the password, for example on Railway)
redis_url = os.getenv('REDIS_URL') or f"redis://{os.getenv('REDIS_HOST', 'redis')}:6379/0"
r = redis.Redis.from_url(redis_url, socket_connect_timeout=3, socket_timeout=3)


def known_voter():
    """The voter id from the cookie, or None if it is missing or not one of ours."""
    voter_id = request.cookies.get('voter_id', '')
    return voter_id if re.fullmatch('[0-9a-f]{16}', voter_id) else None


def page(error=None, status=200):
    # The choice is only remembered for display; the vote that counts is in Postgres.
    choice = request.cookies.get('choice')
    return render_template('vote.html', options=OPTIONS, error=error,
                           choice=choice if choice in OPTIONS else None), status


@app.get('/')
def show():
    return page()


@app.post('/')
def vote():
    choice = request.form.get('vote')
    if choice not in OPTIONS:
        return page('Please choose cats or dogs.', 400)

    voter_id = known_voter() or secrets.token_hex(8)
    try:
        r.rpush('votes', json.dumps({'voter_id': voter_id, 'vote': choice}))
    except redis.RedisError as e:
        app.logger.error('Vote not queued: %s', e)
        return page('Your vote was not saved. Please try again in a moment.', 503)

    # Redirect, so that reloading the page does not send the vote again
    response = redirect('/', code=303)
    https = request.headers.get('X-Forwarded-Proto', request.scheme) == 'https'
    for name, value in (('voter_id', voter_id), ('choice', choice)):
        response.set_cookie(name, value, max_age=ONE_YEAR, httponly=True, samesite='Lax', secure=https)
    return response


@app.get('/results')
def results():
    """The results page is another service; only its address is known here."""
    return redirect(os.getenv('RESULT_URL') or 'http://localhost:8081')


@app.get('/healthz')
def healthz():
    return 'ok'


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.environ.get('PORT', 80)))
