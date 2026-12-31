"""A local page for settling, lot by lot, which source to trust when two disagree.

`build-review <name>` writes a list of items to `reviews/<name>/items.json`.
`review <name>` serves a page that shows them and saves each answer to
`reviews/<name>/answers.json`. The page and server know nothing about any one
list: a new review only needs a builder in `review.lists`.
"""
