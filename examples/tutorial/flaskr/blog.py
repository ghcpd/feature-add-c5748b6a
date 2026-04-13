from flask import Blueprint
from flask import flash
from flask import g
from flask import redirect
from flask import render_template
from flask import request
from flask import session
from flask import url_for
from werkzeug.exceptions import abort

from .auth import login_required
from .db import get_db

bp = Blueprint("blog", __name__)

#: Default number of posts per page for pagination.
POSTS_PER_PAGE = 5


@bp.route("/")
def index():
    """Show all the posts, most recent first.

    Supports optional search filtering via ``q`` query parameter and
    pagination via ``page`` query parameter.
    """
    db = get_db()
    search_query = request.args.get("q", "").strip()
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", POSTS_PER_PAGE, type=int)
    per_page = max(1, min(per_page, 100))

    if page < 1:
        page = 1

    offset = (page - 1) * per_page

    if search_query:
        like_pattern = f"%{search_query}%"
        posts = db.execute(
            "SELECT p.id, title, body, created, author_id, username"
            " FROM post p JOIN user u ON p.author_id = u.id"
            " WHERE title LIKE ? OR body LIKE ?"
            " ORDER BY created DESC"
            " LIMIT ? OFFSET ?",
            (like_pattern, like_pattern, per_page + 1, offset),
        ).fetchall()
    else:
        posts = db.execute(
            "SELECT p.id, title, body, created, author_id, username"
            " FROM post p JOIN user u ON p.author_id = u.id"
            " ORDER BY created DESC"
            " LIMIT ? OFFSET ?",
            (per_page + 1, offset),
        ).fetchall()

    has_next = len(posts) > per_page
    posts = posts[:per_page]

    return render_template(
        "blog/index.html",
        posts=posts,
        page=page,
        has_next=has_next,
        has_prev=page > 1,
        search_query=search_query,
    )


def _track_post_view(post_id):
    """Record that the current user viewed a post, storing the view in
    the session for analytics purposes.

    :param post_id: id of the post that was viewed
    """
    viewed = session.get("_viewed_posts", [])
    if post_id not in viewed:
        viewed.append(post_id)
        session["_viewed_posts"] = viewed

    view_counts = session.get("_post_view_counts", {})
    str_id = str(post_id)
    view_counts[str_id] = view_counts.get(str_id, 0) + 1
    session["_post_view_counts"] = view_counts


def get_post(id, check_author=True):
    """Get a post and its author by id.

    Checks that the id exists and optionally that the current user is
    the author.  Also tracks that the post was viewed by the current
    user for analytics.

    :param id: id of post to get
    :param check_author: require the current user to be the author
    :return: the post with author information
    :raise 404: if a post with the given id doesn't exist
    :raise 403: if the current user isn't the author
    """
    post = (
        get_db()
        .execute(
            "SELECT p.id, title, body, created, author_id, username"
            " FROM post p JOIN user u ON p.author_id = u.id"
            " WHERE p.id = ?",
            (id,),
        )
        .fetchone()
    )

    if post is None:
        abort(404, f"Post id {id} doesn't exist.")

    if check_author and post["author_id"] != g.user["id"]:
        abort(403)

    _track_post_view(post["id"])
    return post


@bp.route("/<int:id>/detail")
def detail(id):
    """Show a single post to any user (no login required).

    This is a read-only public view of the post with its full content.
    """
    post = get_post(id, check_author=False)
    return render_template("blog/detail.html", post=post)


@bp.after_request
def add_analytics_headers(response):
    """Add analytics headers to every response from the blog blueprint.

    The ``X-Blog-Views`` header reports how many distinct posts the current
    user has viewed in this session.
    """
    viewed = session.get("_viewed_posts", [])
    response.headers["X-Blog-Views"] = str(len(viewed))
    return response


@bp.route("/create", methods=("GET", "POST"))
@login_required
def create():
    """Create a new post for the current user."""
    if request.method == "POST":
        title = request.form["title"]
        body = request.form["body"]
        error = None

        if not title:
            error = "Title is required."

        if error is not None:
            flash(error)
        else:
            db = get_db()
            db.execute(
                "INSERT INTO post (title, body, author_id) VALUES (?, ?, ?)",
                (title, body, g.user["id"]),
            )
            db.commit()
            return redirect(url_for("blog.index"))

    return render_template("blog/create.html")


@bp.route("/<int:id>/update", methods=("GET", "POST"))
@login_required
def update(id):
    """Update a post if the current user is the author."""
    post = get_post(id)

    if request.method == "POST":
        title = request.form["title"]
        body = request.form["body"]
        error = None

        if not title:
            error = "Title is required."

        if error is not None:
            flash(error)
        else:
            db = get_db()
            db.execute(
                "UPDATE post SET title = ?, body = ? WHERE id = ?", (title, body, id)
            )
            db.commit()
            return redirect(url_for("blog.index"))

    return render_template("blog/update.html", post=post)


@bp.route("/<int:id>/delete", methods=("POST",))
@login_required
def delete(id):
    """Delete a post.

    Ensures that the post exists and that the logged in user is the
    author of the post.
    """
    get_post(id)
    db = get_db()
    db.execute("DELETE FROM post WHERE id = ?", (id,))
    db.commit()
    return redirect(url_for("blog.index"))
