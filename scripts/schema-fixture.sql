CREATE TABLE customers (
    id INTEGER PRIMARY KEY,
    region TEXT NOT NULL,
    name TEXT NOT NULL
);

CREATE TABLE orders (
    id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    placed_on DATE NOT NULL,
    total_cents INTEGER NOT NULL,
    state TEXT NOT NULL
);

CREATE INDEX orders_customer ON orders (customer_id);

CREATE VIEW revenue_by_region AS
SELECT customer.region, SUM(order_item.total_cents) AS revenue_cents
FROM customers AS customer
JOIN orders AS order_item ON order_item.customer_id = customer.id
GROUP BY customer.region;
