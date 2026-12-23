# Podcast feed discovery

Feed discovery runs in GitHub Actions; Termux is not needed for discovery.

## Run it

1. Open **Actions → Discover and verify podcast feeds**.
2. Choose **Run workflow**.
3. Paste a small JSON manifest into `manifest_json`.
4. Download the `podcast-feed-discovery-report` artifact from the completed run.

Example input:

```json
{
  "shows": [
    {
      "show": "KSR",
      "episodes": [
        {
          "title": "2026-12-22 - KSR",
          "guid": "2afffb81-2679-4ca1-af2f-b5280137cd1b"
        }
      ]
    },
    {
      "show": "Another Podcast",
      "website_url": "https://publisher.example/podcast",
      "episodes": [
        {
          "title": "Exact episode title from the local download"
        }
      ]
    }
  ]
}
```

For each show, the workflow searches Apple's public podcast catalog and, when `website_url` is supplied, checks that publisher site for standard RSS/Atom autodiscovery links. It fetches the resulting feeds and reports exact episode matches. It prefers GUID, then enclosure URL, then a unique exact title. Each feed is fetched once per process and reused for all supplied episodes. This deliberately starts with two complementary discovery sources rather than scraping many overlapping directories for every show.

## Reading the report

- `VERIFIED`: at least one supplied episode matched a dated RSS item using an exact identity rule. Review the publisher title and feed before approving it.
- `CANDIDATE_ONLY`: a candidate feed was found but none of the supplied episodes matched.
- `AMBIGUOUS`: the title occurs more than once and no supplied identifier disambiguates it.
- `LOOKUP_ERROR`: the candidate feed could not be checked.
- `NO_CANDIDATE_FEEDS`: Apple search returned no feed candidates.

The workflow does not edit the production catalog. After human review, add the approved show-to-feed mapping to `data/verified_show_feeds.json`. Unknown and ambiguous episodes remain held by the production resolver.

## Privacy

Only the JSON manifest is sent to GitHub. GitHub retains workflow inputs with the run history. Include only show names and the minimum episode title/GUID/enclosure information needed to verify the feed. Never include audio, M4B files, local file paths, personal notes, or a full listening-history export.
