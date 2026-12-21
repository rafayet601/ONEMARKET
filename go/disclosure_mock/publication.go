package disclosure

import (
	"errors"
	"net/http"
	"strconv"
	"strings"

	ref "onemarket/go/internal/reference"
)

type release struct {
	Label    string  `json:"label"`
	Source   string  `json:"source_hash"`
	Previous string  `json:"previous_hash"`
	Issuer   string  `json:"issuer"`
	Series   string  `json:"series"`
	Version  int     `json:"version"`
	Filed    string  `json:"filed_at"`
	Rules    string  `json:"rule_set_id"`
	Taxonomy string  `json:"taxonomy"`
	Context  context `json:"context"`
	Facts    []fact  `json:"facts"`
	Language string  `json:"language"`
	Text     text    `json:"text"`
}

func (f filing) follows(prev filing, hash string) bool {
	return f.Version == prev.Version+1 && f.Parent == hash && (prev.Version == 0 ||
		(f.Issuer == prev.Issuer && f.Series == prev.Series && f.Context == prev.Context && f.Filed > prev.Filed))
}

// verify checks the entire sequence even when serving an older publication.
// A damaged tail must not silently make a stale revision appear current.
func (r registry) verify(log *ref.Archive, version int) (filing, string, error) {
	var previous, selected filing
	var hash, selectedHash string
	for i := 1; i <= log.Count(); i++ {
		var s source
		id, err := log.Get(i, &s)
		if err != nil || r.validate(s) != nil || !s.Filing.follows(previous, hash) {
			return filing{}, "", errors.New("damaged publication history")
		}
		previous, hash = s.Filing, id
		if i == version {
			selected, selectedHash = previous, id
		}
	}
	if version == 0 {
		return previous, hash, nil
	}
	if selectedHash == "" {
		return filing{}, "", errors.New("unknown publication")
	}
	return selected, selectedHash, nil
}

// Publish atomically appends a validated source to one private series.
// Re-submitting any exact revision is idempotent and never changes the head.
func Publish(root, input, dir string) (string, error) {
	r, err := load(root)
	if err != nil {
		return "", err
	}
	s, id, err := r.parse(input)
	if err != nil {
		return "", err
	}
	err = ref.WithArchive(dir, true, func(log *ref.Archive) error {
		head, hash, err := r.verify(log, 0)
		if err != nil {
			return err
		}
		f := s.Filing
		if f.Version > head.Version && !f.follows(head, hash) {
			return errors.New("not a successor to the published filing")
		}
		return log.Put(f.Version, s)
	})
	if err != nil {
		return "", err
	}
	return id, nil
}

// Read retrieves a published revision in one language. Zero means latest.
func Read(root, dir string, version int, lang string) ([]byte, error) {
	if version < 0 || lang != "en" && lang != "bn" {
		return nil, errors.New("unknown publication or language")
	}
	r, err := load(root)
	if err != nil {
		return nil, err
	}
	var out []byte
	err = ref.WithArchive(dir, false, func(log *ref.Archive) error {
		f, id, err := r.verify(log, version)
		if err != nil || id == "" {
			return errors.New("publication unavailable")
		}
		content := f.English
		if lang == "bn" {
			content = f.Bengali
		}
		out, err = ref.Canonical(release{Label: f.Label, Source: id, Previous: f.Parent, Issuer: f.Issuer, Series: f.Series, Version: f.Version, Filed: f.Filed, Rules: f.Rules, Taxonomy: f.Taxonomy, Context: f.Context, Facts: f.Facts, Language: lang, Text: content})
		return err
	})
	return out, err
}

// Handler is a read-only adapter for a single trusted archive. It opens no
// listener. Path components never become filesystem paths.
func Handler(root, dir string) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		if req.Method != http.MethodGet {
			w.Header().Set("Allow", "GET")
			w.WriteHeader(http.StatusMethodNotAllowed)
			return
		}
		parts := strings.Split(req.URL.Path, "/")
		if len(parts) != 5 || parts[1] != "v1" || parts[2] != "filings" || req.URL.RawQuery != "" {
			http.NotFound(w, req)
			return
		}
		version := 0
		if parts[3] != "latest" {
			n, err := strconv.Atoi(parts[3])
			if err != nil || n <= 0 || strconv.Itoa(n) != parts[3] {
				http.NotFound(w, req)
				return
			}
			version = n
		}
		data, err := Read(root, dir, version, parts[4])
		if err != nil {
			http.NotFound(w, req)
			return
		}
		w.Header().Set("Content-Type", "application/json; charset=utf-8")
		w.Header().Set("Content-Language", parts[4])
		w.Header().Set("X-Content-Type-Options", "nosniff")
		w.Header().Set("ETag", strconv.Quote(ref.Hash(data)))
		w.Write(data)
	})
}
