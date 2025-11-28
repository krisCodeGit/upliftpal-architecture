"""Auth routes for sign-up, sign-in, and logout."""

from flask import render_template, request, redirect, url_for, flash
from flask_login import login_user, logout_user, login_required
from urllib.parse import urlparse
from app.models import User, Preference, Subscription
from app import db
from . import auth_bp
from .forms import RegisterForm, LoginForm

@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    form = RegisterForm()
    if form.validate_on_submit():
        if User.query.filter((User.email == form.email.data) | (User.username == form.username.data)).first():
            flash("User already exists.", "warning")
            return render_template("auth/register.html", form=form)
        u = User(username=form.username.data, email=form.email.data)
        u.set_password(form.password.data)
        db.session.add(u); db.session.commit()
        db.session.add_all([Preference(user_id=u.id), Subscription(user_id=u.id, is_premium=False)])
        db.session.commit()
        flash("Account created. Please log in.", "success")
        return redirect(url_for("auth.login"))
    return render_template("auth/register.html", form=form)

@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    form = LoginForm()
    next_page = request.args.get("next")
    if form.validate_on_submit():
        u = User.query.filter_by(email=form.email.data).first()
        if not u or not u.check_password(form.password.data):
            return render_template("auth/login.html", form=form, error="Invalid credentials")
        login_user(u)
        if next_page and urlparse(next_page).netloc == "":
            return redirect(next_page)
        return redirect(url_for("dashboard"))
    return render_template("auth/login.html", form=form)

@auth_bp.route("/logout")
@login_required
def logout():
    logout_user()
    flash("Logged out.", "info")
    return redirect(url_for("auth.login"))
