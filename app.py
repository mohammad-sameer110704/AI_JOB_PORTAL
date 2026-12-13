from flask import Flask, redirect,render_template,flash,json

app = Flask(__name__)

@app.route('/')
def home():
    return "welcome to home page"
@app.route("/index")
def index():
    return "Welcome to index page"

if __name__=="__main__":
    app.run(debug=True)