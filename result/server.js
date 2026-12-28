const express = require('express');
const { Pool } = require('pg');
const path = require('path');

function createApp(pool) {
    const app = express();

    app.use(express.static(path.join(__dirname, 'public')));

    // API endpoint for vote results
    app.get('/api/results', async (req, res) => {
        res.set('Cache-Control', 'no-store');
        try {
            const result = await pool.query(
                "SELECT vote, COUNT(*) AS count FROM votes WHERE vote IN ('a', 'b') GROUP BY vote"
            );
            const results = { a: 0, b: 0 };
            result.rows.forEach(row => { results[row.vote] = Number(row.count); });
            res.json(results);
        } catch (err) {
            // Not 0-0: that would look like a real result
            console.error('Error querying database:', err.message);
            res.status(503).json({ error: 'Results are not available right now' });
        }
    });

    // The voting page is another service; only its address is known here
    app.get('/vote', (req, res) => res.redirect(process.env.VOTE_URL || 'http://localhost:8082'));

    app.get('/healthz', (req, res) => res.send('ok'));

    return app;
}

function start() {
    const port = process.env.PORT || 8081; // Railway dynamic port
    const pool = new Pool({
        connectionString: process.env.DATABASE_URL,
        connectionTimeoutMillis: 3000
    });
    // Without this, a restart of Postgres would crash the whole app
    pool.on('error', err => console.error('Database connection lost:', err.message));

    const server = createApp(pool).listen(port, '0.0.0.0', () => {
        console.log(`Results app listening on port ${port}`);
    });
    process.on('SIGTERM', () => {
        server.close(() => process.exit(0));
        server.closeAllConnections();
    });
}

if (require.main === module) start();

module.exports = { createApp };
