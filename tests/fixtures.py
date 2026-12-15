"""Small synthetic MyDramaList HTML fixtures.

No network, no saved pages: each string mirrors the structure/selectors the
legacy scraper relied on (``div.box`` search cards, ``h1.film-title``,
``div.content-side .box`` sidebar, ``h3.header`` cast sections,
``div.episode``, calendar ``h2`` day headers + ``div.row``, homepage boxes),
kept compact so parser tests stay readable.
"""

# ---------------------------------------------------------------------------
# Drama search: one normal hit, one hit with no year (must not be dropped),
# one article link (must be filtered out). Wrapped in the results container
# so empty-vs-missing container behaviour can be told apart.
# ---------------------------------------------------------------------------
SEARCH_HTML = """
<html><head><title>Search</title></head><body>
<div class="search-results"><div class="results"><div class="box-body">
  <div class="box">
    <h6 class="title"><a href="/58651-run-on">Run On</a></h6>
    <span class="text-muted">(2020)</span>
    <img class="lazy" data-src="https://i.mydramalist.com/run-on_3m.jpg" src="https://i.mydramalist.com/placeholder.jpg">
    <span class="score">8.5</span>
  </div>
  <div class="box">
    <h6 class="title"><a href="/99999-mystery-drama">Mystery Drama</a></h6>
    <img class="lazy" data-src="https://i.mydramalist.com/mystery_3m.jpg">
    <span class="score">7.9</span>
  </div>
  <div class="box">
    <h6 class="title"><a href="/article/12345-run-on-news">Run On News</a></h6>
    <span class="text-muted">(2021)</span>
    <img class="lazy" data-src="https://i.mydramalist.com/news_3m.jpg">
    <span class="score">9.0</span>
  </div>
</div></div></div>
</body></html>
"""

# Results container present but empty: a valid "no matches" page.
SEARCH_EMPTY_HTML = """
<html><head><title>Search</title></head><body>
<div class="search-results"><div class="results"><div class="box-body">
</div></div></div>
</body></html>
"""

# No results container at all: a blocked / changed / error page, not "no matches".
SEARCH_MISSING_CONTAINER_HTML = """
<html><head><title>Just a moment</title></head><body>
<div class="challenge">Please verify you are human.</div>
</body></html>
"""

# ---------------------------------------------------------------------------
# People search: same card shape, /people/ links, nationality/age meta line.
# ---------------------------------------------------------------------------
PEOPLE_SEARCH_HTML = """
<html><head><title>People Search</title></head><body>
<div class="search-results"><div class="results"><div class="box-body">
  <div class="box">
    <h6 class="title"><a href="/people/14472-song-kang">Song Kang</a></h6>
    <span class="text-muted">South Korean, 32</span>
    <small class="text-muted">Actor</small>
    <img class="lazy" data-src="https://i.mydramalist.com/song-kang_5m.jpg">
    <span class="score">8.8</span>
  </div>
  <div class="box">
    <h6 class="title"><a href="/people/15843-li-yu-jie">Li Yu Jie</a></h6>
    <span class="text-muted">Chinese, 29</span>
    <small class="text-muted">Actress</small>
    <img class="lazy" data-src="https://i.mydramalist.com/li-yu-jie_5m.jpg">
  </div>
</div></div></div>
</body></html>
"""

# ---------------------------------------------------------------------------
# Drama details: canonical link, title, cover, synopsis, sidebar
# Details/Statistics boxes (incl. Director/Screenwriter), native title /
# also-known-as / genres / tags list items, headline rating.
# ---------------------------------------------------------------------------
DRAMA_DETAILS_HTML = """
<html><head>
<title>Run On</title>
<link rel="canonical" href="https://mydramalist.com/58651-run-on">
<meta property="og:description" content="A former track star meets a film translator.">
</head><body>
<div class="app-body">
  <h1 class="film-title">Run On</h1>
  <div class="film-cover"><img src="https://i.mydramalist.com/run-on_4c.jpg"></div>
  <div class="hfs"><b>8.5</b></div>
  <div class="show-synopsis"><p>A former track star meets a film translator and they run toward love. Edit Translation</p></div>
  <ul class="list">
    <li class="list-item"><b>Native Title:</b> 런 온</li>
    <li class="list-item"><b>Also Known As:</b> RunOn , Towards Zero</li>
    <li class="list-item"><b>Genres:</b> <a href="/search?genre=romance">Romance</a>, <a href="/search?genre=drama">Drama</a></li>
    <li class="list-item"><b>Tags:</b> <a href="/search?tag=athlete">Athlete Male Lead</a>, <a href="/search?tag=translator">Translator Female Lead</a> <a href="#">(Vote tags)</a></li>
  </ul>
  <div class="content-side">
    <div class="box">
      <div class="box-header"><h3>Details</h3></div>
      <ul class="list">
        <li class="list-item">Drama: Run On</li>
        <li class="list-item">Country: South Korea</li>
        <li class="list-item">Episodes: 16</li>
        <li class="list-item">Aired: Dec 16, 2020 - Feb 4, 2021</li>
        <li class="list-item">Aired On: Wednesday, Thursday</li>
        <li class="list-item">Original Network: <a href="/network/jtbc">JTBC</a></li>
        <li class="list-item">Duration: 1 hr. 10 min.</li>
        <li class="list-item">Content Rating: 15+ - Teens 15 or older</li>
        <li class="list-item">Director: <a href="/people/20001-lee-jae-hoon">Lee Jae Hoon</a></li>
        <li class="list-item">Screenwriter: <a href="/people/20002-park-shi-hyun">Park Shi Hyun</a></li>
      </ul>
    </div>
    <div class="box">
      <div class="box-header"><h3>Statistics</h3></div>
      <ul class="list">
        <li class="list-item">Score: 8.5 (scored by 12,345 users)</li>
        <li class="list-item">Ranked: #123</li>
        <li class="list-item">Popularity: #456</li>
        <li class="list-item">Watchers: 54,321</li>
      </ul>
    </div>
  </div>
</div>
</body></html>
"""

# Canonical points at a different drama than the one requested.
DRAMA_DETAILS_MISMATCH_HTML = """
<html><head>
<title>Other Drama</title>
<link rel="canonical" href="https://mydramalist.com/99999-other-drama">
</head><body>
<div class="app-body"><h1 class="film-title">Other Drama</h1></div>
</body></html>
"""

# Person canonical, for verify_canonical(kind="people").
PERSON_HTML = """
<html><head>
<title>Song Kang</title>
<link rel="canonical" href="https://mydramalist.com/people/14472-song-kang">
</head><body>
<h1 class="film-title">Song Kang</h1>
</body></html>
"""

# ---------------------------------------------------------------------------
# Cast: h3.header role sections, each followed by ul.list of people.
# ---------------------------------------------------------------------------
CAST_HTML = """
<html><head><title>Run On Cast</title>
<link rel="canonical" href="https://mydramalist.com/58651-run-on/cast">
</head><body>
<h3 class="header">Main Role</h3>
<ul class="list">
  <li class="list-item">
    <a class="text-primary" href="/people/30001-im-si-wan"><b>Im Si Wan</b></a>
    <div><small>Ki Seon Gyeom</small></div>
    <img src="https://i.mydramalist.com/im-si-wan_5m.jpg">
  </li>
  <li class="list-item">
    <a class="text-primary" href="/people/30002-shin-se-kyung"><b>Shin Se Kyung</b></a>
    <div><small>Oh Mi Joo</small></div>
    <img src="https://i.mydramalist.com/shin-se-kyung_5m.jpg">
  </li>
</ul>
<h3 class="header">Director</h3>
<ul class="list">
  <li class="list-item">
    <a class="text-primary" href="/people/20001-lee-jae-hoon"><b>Lee Jae Hoon</b></a>
    <div><small></small></div>
    <img src="https://i.mydramalist.com/lee-jae-hoon_5m.jpg">
  </li>
</ul>
</body></html>
"""

# ---------------------------------------------------------------------------
# Episodes list.
# ---------------------------------------------------------------------------
EPISODES_HTML = """
<html><head><title>Run On Episodes</title>
<link rel="canonical" href="https://mydramalist.com/58651-run-on/episodes">
</head><body>
<div class="episode">
  <h2 class="title"><a href="/58651-run-on/episode/1">Run On Episode 1</a></h2>
  <div class="air-date">Dec 16, 2020</div>
  <img class="img-responsive" src="https://i.mydramalist.com/run-on-ep1_3m.jpg">
</div>
<div class="episode">
  <h2 class="title"><a href="/58651-run-on/episode/2">Run On Episode 2</a></h2>
  <div class="air-date">Dec 17, 2020</div>
  <img class="img-responsive" src="https://i.mydramalist.com/run-on-ep2_3m.jpg">
</div>
</body></html>
"""

# ---------------------------------------------------------------------------
# Calendar: h2 day headers, each followed by div.row of airing items.
# Tuesday is present but empty.
# ---------------------------------------------------------------------------
CALENDAR_HTML = """
<html><head><title>Calendar</title></head><body>
<h2>Monday</h2>
<div class="row">
  <div class="col-md-6">
    <div class="cover-sm"><a href="/58651-run-on"><img class="img-responsive" src="https://i.mydramalist.com/run-on_3m.jpg"></a></div>
    <a class="text-primary _600" href="/58651-run-on">Run On</a>
    <div class="text-sm">Episode 3</div>
    <span class="release-time">21:00</span>
    <span class="calendar-popover-title">JTBC</span>
    <span class="score">8.5</span>
  </div>
</div>
<h2>Tuesday</h2>
<div class="row"></div>
<h2>Wednesday</h2>
<div class="row">
  <div class="col-lg-6">
    <div class="cover-sm"><a href="/746993-my-demon"><img class="img-responsive" src="https://i.mydramalist.com/my-demon_3m.jpg"></a></div>
    <a class="text-primary _600" href="/746993-my-demon">My Demon</a>
    <div class="text-sm">Episode 5</div>
    <span class="release-time">22:00</span>
    <span class="calendar-popover-title">SBS</span>
    <span class="score">8.7</span>
  </div>
</div>
</body></html>
"""

# ---------------------------------------------------------------------------
# Homepage: Top Airing box (with watchers), Today's Birthdays box
# ("Chinese, 38" meta), Latest News box (article links). Box/header/body
# structure mirrors MDL sidebar boxes.
# ---------------------------------------------------------------------------
HOMEPAGE_HTML = """
<html><head><title>MyDramaList</title></head><body>
<div class="box top-airing" id="top-airing">
  <div class="box-header"><h3>Top Airing</h3></div>
  <div class="box-body">
    <ul class="list">
      <li class="list-item">
        <span class="rank">1</span>
        <a href="/58651-run-on"><img class="lazy" data-src="https://i.mydramalist.com/run-on_3m.jpg" src="https://i.mydramalist.com/run-on_3m.jpg"></a>
        <a class="text-primary" href="/58651-run-on"><b>Run On</b></a>
        <span class="score">8.5</span>
        <small class="text-muted watchers">54,321 watchers</small>
      </li>
      <li class="list-item">
        <span class="rank">2</span>
        <a href="/746993-my-demon"><img class="lazy" data-src="https://i.mydramalist.com/my-demon_3m.jpg" src="https://i.mydramalist.com/my-demon_3m.jpg"></a>
        <a class="text-primary" href="/746993-my-demon"><b>My Demon</b></a>
        <span class="score">8.7</span>
        <small class="text-muted watchers">43,210 watchers</small>
      </li>
    </ul>
  </div>
</div>
<div class="box birthdays" id="birthdays">
  <div class="box-header"><h3>Today's Birthdays</h3></div>
  <div class="box-body">
    <ul class="list">
      <li class="list-item">
        <a href="/people/15843-li-yu-jie"><img class="lazy" data-src="https://i.mydramalist.com/li-yu-jie_5m.jpg" src="https://i.mydramalist.com/li-yu-jie_5m.jpg"></a>
        <a class="text-primary" href="/people/15843-li-yu-jie"><b>Li Yu Jie</b></a>
        <small class="text-muted">Chinese, 38</small>
      </li>
      <li class="list-item">
        <a href="/people/14472-song-kang"><img class="lazy" data-src="https://i.mydramalist.com/song-kang_5m.jpg" src="https://i.mydramalist.com/song-kang_5m.jpg"></a>
        <a class="text-primary" href="/people/14472-song-kang"><b>Song Kang</b></a>
        <small class="text-muted">South Korean, 32</small>
      </li>
    </ul>
  </div>
</div>
<div class="box news" id="news">
  <div class="box-header"><h3>Latest News</h3></div>
  <div class="box-body">
    <ul class="list">
      <li class="list-item">
        <a href="/article/12345-run-on-season-two"><img class="lazy" data-src="https://i.mydramalist.com/news1_3m.jpg" src="https://i.mydramalist.com/news1_3m.jpg"></a>
        <a class="text-primary" href="/article/12345-run-on-season-two"><b>Run On Season Two Announced</b></a>
        <small class="text-muted datetime">Dec 15, 2026</small>
        <small class="text-muted author">by MDL News Team</small>
      </li>
      <li class="list-item">
        <a href="/article/12346-my-demon-ratings"><img class="lazy" data-src="https://i.mydramalist.com/news2_3m.jpg" src="https://i.mydramalist.com/news2_3m.jpg"></a>
        <a class="text-primary" href="/article/12346-my-demon-ratings"><b>My Demon Ratings Rise</b></a>
        <small class="text-muted datetime">Dec 14, 2026</small>
        <small class="text-muted author">by MDL News Team</small>
      </li>
    </ul>
  </div>
</div>
</body></html>
"""
