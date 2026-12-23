# Olist ontology: summary

Generated from ontology/olist.ttl and the files it uses (`just ontology`). Do not edit by hand.

SPARQL endpoint: Ontop over the lake (no data copied). Prefixes: `: <https://lakehouse.lab/olist/ontology#>`, `skos: <http://www.w3.org/2004/02/skos/core#>`, `xsd: <http://www.w3.org/2001/XMLSchema#>`. Subclasses are inferred: a `:Sale` is also an `:Order`.

## Classes

- **:Customer** (subclass of schema:Person): A person who placed at least one order, identified by customer_unique_id. The source column customer_id is issued per order and does NOT identify a person: one person can have several customer_id values. Count customers as distinct Customer instances, never as distinct customer_id values.
- **:LateDelivery** (subclass of :Sale): A sale (delivered order) that reached the customer on a date after its estimated delivery date: :deliveryDate > :estimatedDeliveryDate. Dates are compared, not timestamps; a delivery later on the estimated day is on time. Sales without a recorded delivery date are not late. Late delivery is a comparison of two dates, not an order status.
- **:Metric**: A business metric of the metrics layer (MetricFlow, exported to Apache Ossie in semantic/olist.ossie.yaml). metrics.ttl describes each one: its label, definition, SQL expression, and the concept it measures (:measures).
- **:Order** (same as schema:Order): An order placed on the marketplace, of any status (delivered, shipped, canceled, unavailable, invoiced, processing, created, approved). Not every order is a sale: see Sale.
- **:OrderItem**: One line of an order: one unit of one product sold by one seller, with its price and freight. An order with two units of the same product has two items.
- **:Payment**: One payment towards an order (an order can be paid in several payments, e.g. a voucher plus a credit card). Payment values are not revenue.
- **:Product** (same as schema:Product): A product listed on the marketplace, classified in one product category (a SKOS concept in vocab/categories.ttl).
- **:RepeatCustomer** (subclass of :Customer): A customer (person) with more than one sale, i.e. more than one delivered order. Orders that were not delivered do not count. Each repeat customer is also a Customer, and :deliveredOrderCount gives the number of sales.
- **:Review** (subclass of schema:Review): A customer's review of an order, with a score from 1 (worst) to 5 (best).
- **:Sale** (subclass of :Order): An order with status delivered. Only sales count towards revenue, the number of sales, late deliveries and repeat customers. Revenue means GMV: the sum of the item prices (:itemPrice of the order's items) of sales, attributed to the order's purchase date (:purchaseDate). Revenue excludes freight and is not based on payments; the variants 'GMV plus freight' and 'payments of delivered orders' are named as such and are never called revenue.
- **:Seller** (subclass of schema:Organization): A merchant selling products through the marketplace.

## Relationships

- `:hasItem` (:Order → :OrderItem)
- `:hasPayment` (:Order → :Payment)
- `:inCategory` (:Product → skos:Concept): The product's category, a concept of the product category scheme (vocab/categories.ttl).
- `:locatedIn` (any → skos:Concept): The Brazilian state of a customer or seller, a concept of the geography scheme (vocab/geography.ttl). Each state has its macro-region as skos:broader. A customer is located by their most recent order.
- `:measures` (:Metric → any): Links a metric to the class of things it counts or sums, e.g. GMV measures :Sale.
- `:ofProduct` (:OrderItem → :Product)
- `:partOfOrder` (:OrderItem → :Order)
- `:placedBy` (:Order → :Customer): The customer (person) who placed the order.
- `:reviewOf` (:Review → :Order)
- `:soldBy` (:OrderItem → :Seller)

## Attributes

- `:customerUniqueId` (:Customer → xsd:string): The person's identifier (source column customer_unique_id).
- `:deliveredOrderCount` (:Customer → xsd:integer): Number of sales (delivered orders) of the customer; present only for customers with at least one sale. More than one makes a RepeatCustomer.
- `:deliveryDate` (:Order → xsd:date): Date the order reached the customer (absent if not delivered).
- `:estimatedDeliveryDate` (:Order → xsd:date): Delivery date promised to the customer when the order was placed.
- `:freightValue` (:OrderItem → xsd:decimal): Freight charged for the item in BRL. Not part of revenue.
- `:installments` (:Payment → xsd:integer)
- `:itemPrice` (:OrderItem → xsd:decimal): Price of the item in BRL, excluding freight. GMV (revenue) is the sum of item prices of sales.
- `:orderId` (:Order → xsd:string)
- `:orderStatus` (:Order → xsd:string): Lifecycle status of the order. 'delivered' means the order is a Sale.
- `:paymentType` (:Payment → xsd:string): credit_card, boleto, voucher, debit_card or not_defined.
- `:paymentValue` (:Payment → xsd:decimal): Amount of the payment in BRL.
- `:productId` (:Product → xsd:string)
- `:purchaseDate` (:Order → xsd:date): Date the order was placed. Revenue and sales are attributed to this date.
- `:reviewScore` (:Review → xsd:integer): Score from 1 (worst) to 5 (best).
- `:sellerId` (:Seller → xsd:string)
- `:sqlExpression` (:Metric → xsd:string): The metric's expression as exported to Ossie, over the semantic model's datasets.

## Vocabularies (SKOS)

- `cat:scheme` Olist product categories: 73 concepts.
  `skos:prefLabel` in English and Portuguese, `skos:notation` is the source name (e.g. agro industry and commerce, air conditioning, art, arts and craftmanship, audio, ...).
- `geo1:scheme` Brazilian regions and states: 32 concepts.
  Top concepts (English `skos:prefLabel`; Portuguese labels too): Central-West, North, Northeast, South, Southeast. States have their region as `skos:broader`.

## Metrics (from the metrics layer)

Each metric is also in the graph as a `:Metric` with `rdfs:label`, `rdfs:comment`, `:sqlExpression` and `:measures`.

- `average_order_value` (Average order value, measures :Sale): GMV per delivered order.
- `average_review_score` (Average review score, measures :Review): Mean review score (1 to 5) over all reviews, attributed to the order's purchase date.
- `customers` (Customers, measures :Customer): Distinct people (customer_unique_id) who placed an order of any status. customer_id is issued per order and does not identify a person.
- `customers_with_sale` (Customers with a sale, measures :Customer): People with at least one delivered order, by the date of their first one.
- `delivered_orders` (Sales (delivered orders), measures :Sale): Number of sales. A sale is an order with status delivered.
- `gmv` (GMV (revenue), measures :Sale): Revenue. Gross merchandise value: sum of item prices of delivered orders, attributed to the purchase date. Excludes freight and is not based on payments.
- `gmv_plus_freight` (GMV plus freight, measures :Sale): Item prices plus freight of delivered orders. A revenue variant, not revenue.
- `items_sold` (Items sold, measures :OrderItem): Item lines of delivered orders.
- `late_deliveries` (Late deliveries, measures :LateDelivery): Delivered orders that reached the customer on a date after the estimated delivery date.
- `late_delivery_rate` (Late delivery rate, measures :LateDelivery): Late deliveries as a share of delivered orders.
- `orders_placed` (Orders placed, measures :Order): Orders of any status, including canceled and undelivered ones.
- `payments_delivered` (Payments of delivered orders, measures :Sale): Payment values of delivered orders. A revenue variant, not revenue.
- `repeat_customer_rate` (Repeat customer rate, measures :RepeatCustomer): Repeat customers as a share of people with at least one delivered order.
- `repeat_customers` (Repeat customers, measures :RepeatCustomer): People with more than one delivered order, by the date of their first one.
- `review_score_sum` (Sum of review scores, measures :Review): Helper for average_review_score.
- `reviews` (Reviews, measures :Review): Reviews of orders of any status.

## Example queries

Customers: distinct people (customer_unique_id), any order status.

```sparql
SELECT (COUNT(?customer) AS ?value) WHERE { ?customer a :Customer . }
```

Revenue: GMV, the item prices of sales (delivered orders).

```sparql
SELECT (SUM(?price) AS ?value) WHERE {
  ?order a :Sale ; :hasItem ?item .
  ?item :itemPrice ?price .
}
```

Late deliveries: sales delivered on a date after the estimated delivery date.

```sparql
SELECT (COUNT(?order) AS ?value) WHERE { ?order a :LateDelivery . }
```

Late deliveries worked out from the dates, without the LateDelivery class (must agree).

```sparql
SELECT (COUNT(?order) AS ?value) WHERE {
  ?order a :Sale ; :deliveryDate ?delivered ; :estimatedDeliveryDate ?estimated .
  FILTER (?delivered > ?estimated)
}
```

Repeat customers: people with more than one sale.

```sparql
SELECT (COUNT(?customer) AS ?value) WHERE { ?customer a :RepeatCustomer . }
```

PLAN.md's example: customers in the South region with more than one delivered order.

```sparql
SELECT (COUNT(DISTINCT ?customer) AS ?value) WHERE {
  ?customer a :RepeatCustomer ; :locatedIn ?state .
  ?state skos:broader ?region .
  ?region skos:prefLabel "South"@en .
}
```

Number of sales (delivered orders).

```sparql
SELECT (COUNT(?order) AS ?value) WHERE { ?order a :Sale . }
```
